import os
import socket
import threading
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

    def test_who_has_the_database_serves_it(self):
        me = self.others[-1]
        self.assertEqual(self.homes.choose(b'a.example.com', me, True), self.first, "a free home first")
        for lane in range(6):
            if lane != me:
                self.homes.set_busy(lane, True)
        self.assertIn(self._choose(), (self.first, self.second))
        self.assertEqual(self.homes.choose(b'a.example.com', me, True), me)

    def _request(self, host):
        return self._connection(b'GET / HTTP/1.0\r\nHost: %s\r\n\r\n' % host)

    def test_help_in_a_rush_only_with_what_is_loaded(self):
        for lane in range(6):
            self.homes.set_busy(lane, lane != 5)
        for host in (b'a', b'b', b'a'):
            self.assertTrue(self.homes.give(self._request(host), 1, 0))
        self.assertIsNone(self.homes.help(5, lambda _host: False))
        self.assertEqual(self.homes.waiting(1), 3)
        client = self.homes.help(5, lambda host: host == b'a')
        self.addCleanup(client.close)
        self.assertEqual(self.homes.address(client), b'a')
        self.assertIsNone(self.homes.help(5, lambda host: host == b'a'), "the next one is of a database it has not")
        self.assertEqual(self.homes.waiting(1), 2)
        self.assertEqual(self.homes.first_address(1), b'b', "still in its order, and still there")

    def test_help_when_calm(self):
        self.homes.set_busy(1, True)
        for _i in range(homes.QUEUE + 1):
            self.homes.give(self._request(b'a'), 1, 0)
        client = self.homes.help(5, lambda _host: False)
        self.addCleanup(client.close)
        self.assertEqual(self.homes.waiting(1), homes.QUEUE)
        self.assertIsNone(self.homes.help(5, lambda _host: False), "few enough for the home itself")
        self.homes.set_busy(1, False)
        self.assertIsNone(self.homes.help(5, lambda _host: True), "its worker takes it itself")

    def test_help_gives_back_what_it_did_not_look_at(self):
        """Between the look and the taking somebody else was faster."""
        for lane in range(6):
            self.homes.set_busy(lane, lane != 5)
        self.homes.give(self._request(b'b'), 1, 0)
        with patch.object(self.homes, 'first_address', return_value=b'a'):
            self.assertIsNone(self.homes.help(5, lambda host: host == b'a'))
        self.assertEqual(self.homes.waiting(1), 1)
        self.assertEqual(self.homes.first_address(1), b'b')

    def test_look_leaves_the_connection_as_it_is(self):
        fds = len(os.listdir('/proc/self/fd'))
        client = self._request(b'a')
        self.homes.give(client, 1, 0)
        before = len(os.listdir('/proc/self/fd'))
        for _i in range(50):
            self.assertEqual(self.homes.first_address(1), b'a')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before, "no handle is left behind")
        self.assertGreater(before, fds)
        self.assertIsNone(self.homes.first_address(2))
        self.homes.give(self._connection(), 2, 0)
        self.assertIsNone(self.homes.first_address(2), "silent: no waiting for it")
        client = self.homes.take(1, 1)
        self.addCleanup(client.close)
        self.assertEqual(client.recv(3), b'GET')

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

    def test_one_leaves_at_a_time(self):
        self.assertTrue(self.homes.may_leave(3))
        self.assertFalse(self.homes.is_open(3), "nobody sends it more")
        self.assertFalse(self.homes.may_leave(1))
        self.assertTrue(self.homes.is_open(1))
        self.homes.set_open(3, True)
        self.assertTrue(self.homes.may_leave(1), "the next one, once its successor is there")

    def test_two_want_to_leave_at_the_same_moment(self):
        really = self.homes.set_open

        def both(lane, value):      # the other one closes between this one's look and its own closing
            really(1 if lane == 4 else 4, False)
            really(lane, value)
        for lane, goes in ((1, True), (4, False)):
            for place in range(6):
                really(place, True)
            with patch.object(self.homes, 'set_open', both):
                self.assertIs(self.homes.may_leave(lane), goes)

    def test_note_for_the_next_one(self):
        self.assertEqual(self.homes.take_note(2), [])
        self.homes.leave_note(2, ['b', 'a'])
        self.homes.leave_note(3, ['c'])
        self.assertEqual(self.homes.take_note(2), ['b', 'a'])
        self.assertEqual(self.homes.take_note(2), [], "once")
        self.homes.leave_note(3, ['name%05d' % i for i in range(3000)])
        self.assertEqual(self.homes.take_note(3)[:2], ['name00000', 'name00001'])
        self.assertEqual(self.homes.take_note(4), [])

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

    def _served(self, *names):
        for name in names:
            threading.current_thread().dbname = name
            self.worker.note_served()

    def test_the_next_worker_has_the_databases_before_it_opens(self):
        self.addCleanup(setattr, threading.current_thread(), 'dbname', getattr(threading.current_thread(), 'dbname', None))
        self.worker.served, self.room = {}, True
        self._served('db3', 'db7', 'gone', 'db9')
        self.closed = {'db7'}
        opened = []
        self.worker.multi.pipe_ping = lambda _pipe: opened.append(self.homes.is_open(0))
        self.worker.watchdog_pipe = None
        self.worker.inherit()
        self.assertEqual(list(self.loaded), ['db9', 'db3'], "the last asked for first; not what moved or is upgraded")
        self.assertEqual(opened, [False, False])
        self.assertTrue(self.homes.is_open(0))

    def test_memory_limit_waits_for_the_others(self):
        from app.service import server      # noqa: PLC0415
        worker = self.worker
        worker.request_count, worker.request_max, worker.ppid = 0, 10, os.getppid()
        worker.memory_limits = lambda: (1000, 2000)
        self.patch(server, 'set_limit_memory_hard', lambda _limit: None)
        self.patch(server.resource, 'setrlimit', lambda *_args: None)
        used = [1100]
        self.patch(server, 'memory_info', lambda _process: used[0])
        self.homes.set_open(2, False)
        worker.check_limits()
        self.assertTrue(worker.alive, "another one starts again just now")
        used[0] = 1600
        worker.check_limits()
        self.assertFalse(worker.alive, "too close to the hard limit")
        worker.alive, used[0] = True, 1100
        self.homes.set_open(2, True)
        worker.check_limits()
        self.assertFalse(worker.alive)
        self.assertFalse(self.homes.is_open(0))
