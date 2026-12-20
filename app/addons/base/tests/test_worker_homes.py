import os
import socket
import time
from unittest.mock import patch

from app.service import homes
from app.tests.common import BaseCase, tagged


@tagged('-at_install', 'post_install')
class TestWorkerHomes(BaseCase):
    def setUp(self):
        super().setUp()
        self.homes = homes.Homes(6)
        self.addCleanup(self.homes.close)
        for lane in range(6):
            self.homes.set_open(lane, True)
        self.first, self.second, *self.others = self.homes.rank(b'a.example.com')

    def _choose(self, me=None):
        return self.homes.choose(b'a.example.com', self.others[-1] if me is None else me)

    def _connection(self, data=b''):
        here, there = socket.socketpair()
        self.addCleanup(there.close)
        there.sendall(data)
        return here

    def test_homes_are_spread(self):
        first = [self.homes.rank(b'%d.example.com' % i)[0] for i in range(600)]
        for lane in range(6):
            self.assertGreater(first.count(lane), 60)

    def test_first_home_then_second(self):
        self.assertEqual(self._choose(), self.first)
        self.assertEqual(self._choose(me=self.second), self.first)
        self.homes.set_busy(self.first, True)
        self.assertEqual(self._choose(), self.second)

    def test_others_help_when_many_wait(self):
        for lane in (self.first, self.second):
            self.homes.set_busy(lane, True)
            for _i in range(homes.QUEUE):
                self.assertIn(self._choose(), (self.first, self.second))
                self.assertTrue(self.homes.give(self._connection(), lane, 0))
        self.assertEqual(self._choose(), self.others[0])

    def test_nobody_helps_in_a_rush(self):
        for lane in range(6):
            self.homes.set_busy(lane, True)
        for lane in (self.first, self.second):
            for _i in range(2 * homes.QUEUE):
                self.homes.give(self._connection(), lane, 0)
        self.assertIn(self._choose(), (self.first, self.second))

    def test_nothing_for_who_is_away_or_closed(self):
        self.homes.set_busy(self.first, True)
        self.homes.set_busy(self.second, True)
        with patch.object(homes.time, 'monotonic', return_value=time.monotonic() + homes.LONG + 1):
            self.assertEqual(self._choose(), self.others[0])
        self.homes.set_open(self.first, False)
        self.homes.set_busy(self.second, False)
        self.assertEqual(self._choose(), self.second)

    def test_hand_over(self):
        self.assertIsNone(self.homes.take(1, 1))
        client = self._connection(b'GET / HTTP/1.0\r\nX: y\r\nHost: A.example.com:80\r\n\r\n')
        self.assertEqual(self.homes.address(client), b'a.example.com')
        self.assertTrue(self.homes.give(client, 1, 0))
        self.assertEqual(self.homes.waiting(1), 1)
        self.assertIsNone(self.homes.take_over(2), "its worker is there")
        client = self.homes.take(1, 1)
        self.addCleanup(client.close)
        self.assertEqual(client.recv(14), b'GET / HTTP/1.0', "nothing was taken from it")
        self.assertEqual(self.homes.waiting(1), 0)

    def test_taken_over(self):
        self.homes.give(self._connection(b'x'), 1, 0)
        self.homes.set_busy(1, True)
        with patch.object(homes.time, 'monotonic', return_value=time.monotonic() + homes.LONG + 1):
            client = self.homes.take_over(2)
        self.addCleanup(client.close)
        self.assertEqual(client.recv(1), b'x')
        self.assertEqual(self.homes.waiting(1), 0)

    def test_between_processes(self):
        self.homes.give(self._connection(b'x'), 1, 0)
        pid = os.fork()
        if not pid:
            os._exit(0 if self.homes.take(1, 1).recv(1) == b'x' else 1)
        self.assertEqual(os.waitpid(pid, 0)[1], 0)
        self.assertEqual(self.homes.waiting(1), 0)

    def test_silent_connection(self):
        self.assertIsNone(self.homes.address(self._connection()))


@tagged('-at_install', 'post_install')
class TestCronHomes(BaseCase):
    def setUp(self):
        super().setUp()
        from app.service import server      # noqa: PLC0415
        self.homes = homes.Homes(3)
        self.addCleanup(self.homes.close)
        self.workers = []
        for place in range(3):
            self.homes.set_open(place, True)
            worker = object.__new__(server.WorkerCron)
            worker.place, worker.multi = place, type('Multi', (), {'homes_cron': self.homes})
            self.workers.append(worker)
        self.names = ['db%s' % i for i in range(60)]

    def _visited(self):
        return [[name for name in self.names if worker._visits(name)] for worker in self.workers]

    def test_each_database_once(self):
        visited = self._visited()
        self.assertEqual(sorted(sum(visited, [])), sorted(self.names))
        self.assertTrue(all(len(names) > 8 for names in visited))

    def test_others_step_in_for_a_long_job(self):
        before = self._visited()
        self.homes.set_busy(0, True)
        with patch.object(homes.time, 'monotonic', return_value=time.monotonic() + 11):
            after = self._visited()
        self.assertEqual(sorted(after[1] + after[2]), sorted(self.names))
        self.assertLessEqual(set(before[1]), set(after[1]))


@tagged('-at_install', 'post_install')
class TestWarmUp(BaseCase):
    def setUp(self):
        super().setUp()
        from app.service import server      # noqa: PLC0415
        self.homes = homes.Homes(4)
        self.addCleanup(self.homes.close)
        for place in range(4):
            self.homes.set_open(place, True)
        self.loaded, self.known = {}, {'%s.example.com' % i: 'db%s' % i for i in range(40)}
        self.closed = set()
        self.patch(homes, 'databases', lambda: self.known)
        self.patch(homes, 'may_open', lambda name: name not in self.closed)
        test = self

        class FakeRegistry:
            registries = self.loaded

            def __new__(cls, name):
                test.loaded[name] = True
        self.patch(server, 'Registry', FakeRegistry)
        self.worker = object.__new__(server.WorkerHTTP)
        self.worker.place, self.worker.multi = 0, type('Multi', (), {'homes': self.homes})
        self.worker.pid, self.worker.alive, self.worker.not_warm = 1, True, {}
        self.room = False
        self.worker.has_room = lambda: self.room

    def _mine(self, home=0):
        return {name for address, name in self.known.items() if self.homes.rank(address.encode())[home] == 0}

    def test_its_own_one_at_a_time(self):
        self.worker.warm_up()
        self.assertEqual(len(self.loaded), 1)
        for _i in range(40):
            self.worker.warm_up()
        self.assertEqual(set(self.loaded), self._mine())
        self.assertFalse(self.homes.busy_for(0))

    def test_then_those_it_helps_with_while_there_is_room(self):
        first, second = self._mine(), self._mine(1)
        self.assertTrue(first and second)
        for _i in range(60):
            self.worker.warm_up()
        self.assertEqual(set(self.loaded), first, "no room")
        self.room = True
        for _i in range(60):
            self.worker.warm_up()
        self.assertEqual(set(self.loaded), first | second)
        self.assertEqual(set(list(self.loaded)[:len(first)]), first, "its own come first")

    def test_room(self):
        from app.service import server      # noqa: PLC0415
        del self.worker.has_room
        self.worker.memory_limits = lambda: (1000, 2000)
        for used, room in ((599, True), (600, False)):
            self.patch(server, 'memory_info', lambda _process, used=used: used)
            self.assertIs(self.worker.has_room(), room)
        self.worker.memory_limits = lambda: (0, 0)
        self.assertTrue(self.worker.has_room())

    def test_not_in_a_rush_nor_under_upgrade(self):
        for place in (1, 2, 3):
            self.homes.set_busy(place, True)
        self.worker.warm_up()
        self.assertFalse(self.loaded)
        self.homes.set_busy(1, False)
        self.closed = set(self.known.values())
        self.worker.warm_up()
        self.assertFalse(self.loaded)
        self.closed = set()
        self.worker.warm_up()
        self.assertEqual(len(self.loaded), 1, "once the upgrade is over")

    def test_lets_go_of_what_moved(self):
        self.loaded.update({'gone%s' % i: True for i in range(11)})
        self.worker.warm_up()
        self.assertFalse(self.worker.alive)
