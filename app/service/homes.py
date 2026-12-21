"""Every address has two home workers.

Any worker of a prefork server can serve any database, and used to: with many databases each worker loaded all of them,
reached its memory limit after some fifty requests, and started again with none. With 50 customers at once the workers
did little else than load databases.

A free worker still takes the next connection, but looks at the address it is for and hands it to one of the two workers
that serve this address, so that a database is loaded in two workers instead of in all. The rules:

* the first home if it is free, else the second;
* both have work: whoever has the database in memory already and is free. Else the home with less to do. Workers that
  would have to load the database help only when more than ``QUEUE`` wait there and a third of the workers is free, so a
  server with one busy database uses its workers, but in a rush nobody loads the databases of others: that takes longer
  than what is waited for, and makes the rush worse;
* the same who may help take what waits at a home already, before they take new connections: otherwise the new ones are
  served at once and those that came in a rush wait behind the two homes, for half a minute with a thousand people;
* a worker that is at the same request for ``LONG`` seconds (a report) gets nothing more, and what already waits for it is
  taken over by the next free worker; after ``SOON`` seconds already if a third is free.

A worker that has reached its memory limit waits with leaving until all the others are open: they start together and
grow alike, so they used to leave together, and everybody waited until all databases were loaded again. The next worker at
its place first loads the databases that its predecessor served, named in shared memory, and only then opens; meanwhile
the other home of each address serves it.

The workers of scheduled jobs use the same places to share the databases among them (see WorkerCron).

Connections travel between the workers over socket pairs made before the fork; the parent keeps them open, so the next
worker in the place of one that ended finds what waited for it. The counters are in shared memory. Each is written by one
process only, so no lock is needed.
"""
import contextlib
import hashlib
import mmap
import re
import socket
import struct
import time

QUEUE = 2       # connections waiting at a home before others help
LOOK = 0.05     # seconds after which a free worker looks again, while somebody waits at another one
SOON = 2        # seconds at one request after which a worker counts as away when others are free
LONG = 6        # the same when they are not: longer than loading a database takes in a rush
HEAD = 4096     # bytes looked at to find the address
NOTE = 8192     # bytes per place for the names of the databases served there
INHERIT = 60    # seconds at most that a new worker loads those of its predecessor before it opens

# set by the module that knows the addresses (ht_saas_dbrouter): {address: database} of what this server serves now, and
# whether a database may be opened at this moment. Without them nothing is loaded before somebody asks for it.
databases = None
may_open = None


def left_behind(loaded, names):
    """Many databases in memory that this server does not serve: in a release they moved to its other copy."""
    return len(set(loaded).difference(names)) > 10

_HOST = re.compile(rb'\r\nhost:[ \t]*([^\r\n:]+)', re.IGNORECASE)


class Homes:
    def __init__(self, size):
        self.size = size
        self.lanes = [socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET) for _ in range(size)]
        for pair in self.lanes:
            for end in pair:
                end.setblocking(False)
        # [sender][lane] given, [taker][lane] taken, then per lane: open, busy since
        self._memory = mmap.mmap(-1, 8 * (2 * size * size + 2 * size))
        self._notes = mmap.mmap(-1, NOTE * size)
        self._ranks = {}

    def close(self):
        for pair in self.lanes:
            for end in pair:
                end.close()

    # -- the shared numbers

    def _get(self, kind, index):
        return struct.unpack_from(kind, self._memory, 8 * index)[0]

    def _set(self, kind, index, value):
        struct.pack_into(kind, self._memory, 8 * index, value)

    def _count(self, table, process, lane):
        index = table * self.size * self.size + process * self.size + lane
        self._set('q', index, self._get('q', index) + 1)

    def waiting(self, lane):
        given, taken = (sum(self._get('q', table * self.size * self.size + process * self.size + lane)
                            for process in range(self.size)) for table in (0, 1))
        return max(given - taken, 0)

    def is_open(self, lane):
        return self._get('q', 2 * self.size * self.size + lane) == 1

    def set_open(self, lane, value):
        self._set('q', 2 * self.size * self.size + lane, int(value))
        self.set_busy(lane, False)

    def busy_for(self, lane):
        since = self._get('d', 2 * self.size * self.size + self.size + lane)
        return max(time.monotonic() - since, 1e-6) if since else 0

    def set_busy(self, lane, value):
        self._set('d', 2 * self.size * self.size + self.size + lane, time.monotonic() if value else 0)

    def load(self, lane):
        return self.waiting(lane) + (1 if self.busy_for(lane) else 0)

    def calm(self):
        """A third of the workers has nothing to do."""
        return 3 * sum(self.is_open(lane) and not self.load(lane) for lane in range(self.size)) >= self.size

    def may_leave(self, lane):
        """The worker at ``lane`` wants to start again: True, and the place is closed, when no other place is. Two that
        ask at the same moment: the first in order goes."""
        others = [other for other in range(self.size) if other != lane]
        if not all(self.is_open(other) for other in others):
            return False
        self.set_open(lane, False)
        if all(self.is_open(other) for other in others if other < lane):
            return True
        self.set_open(lane, True)
        return False

    # -- what the next worker at a place should have loaded

    def leave_note(self, lane, names):
        data = '\n'.join(names).encode()[:NOTE - 2]
        struct.pack_into('H%ds' % len(data), self._notes, NOTE * lane, len(data), data)

    def take_note(self, lane):
        """The names left at ``lane``, once: whatever happens with one of them does not happen again and again."""
        size = struct.unpack_from('H', self._notes, NOTE * lane)[0]
        data = self._notes[NOTE * lane + 2:NOTE * lane + 2 + size]
        self.leave_note(lane, [])
        return data.decode(errors='ignore').split('\n') if data else []

    # -- whose connection is it

    def rank(self, address):
        """All places, the homes of this address first: the same in every worker, and the others of each address differ."""
        rank = self._ranks.get(address)
        if rank is None:
            if len(self._ranks) > 10000:
                self._ranks.clear()
            rank = self._ranks[address] = sorted(
                range(self.size), key=lambda lane: hashlib.blake2b(b'%d %s' % (lane, address), digest_size=8).digest())
        return rank

    def choose(self, address, me, loaded=False):
        """The place that serves the connection; ``me``, who asks, is free; ``loaded``: and has the database."""
        rank = [lane for lane in self.rank(address) if lane == me or self.is_open(lane)]
        load = {lane: 0 if lane == me else self.load(lane) for lane in rank}
        calm = self.calm()
        homes = [lane for lane in rank[:2] if lane == me or self.busy_for(lane) < (SOON if calm else LONG)]
        for lane in homes:
            if not load[lane]:
                return lane
        if loaded:
            return me
        if homes:
            best = min(homes, key=load.get)
            if load[best] <= QUEUE or not calm:
                return best
        return next((lane for lane in rank if not load[lane]), me)

    @staticmethod
    def address(client):
        """The host that a fresh connection asks for, without taking anything from it; None: not (yet) to be seen."""
        with contextlib.suppress(OSError):
            client.settimeout(0.05)
            if found := _HOST.search(client.recv(HEAD, socket.MSG_PEEK)):
                return found[1].strip().lower()
        return None

    # -- handing over

    def give(self, client, lane, me):
        """True: the worker at ``lane`` has it now."""
        try:
            socket.send_fds(self.lanes[lane][0], [b'.'], [client.fileno()])
        except OSError:     # full
            return False
        self._count(0, me, lane)
        client.close()
        return True

    def take(self, lane, me):
        """The next connection that waits at ``lane``, or None."""
        try:
            _data, fds, _flags, _address = socket.recv_fds(self.lanes[lane][1], 1, 1)
        except OSError:
            return None
        if not fds:
            return None
        self._count(1, me, lane)
        return socket.socket(fileno=fds[0])

    def anybody_waits(self):
        return any(self.waiting(lane) for lane in range(self.size))

    def first_address(self, lane):
        """The host asked for by the connection that waits longest at ``lane``, which stays there. None: nobody waits,
        or it is not to be seen."""
        with contextlib.suppress(OSError):
            # not socket.recv_fds: it takes flags and ignores them, so it would take the connection away
            _data, control, _flags, _address = self.lanes[lane][1].recvmsg(1, socket.CMSG_LEN(4), socket.MSG_PEEK)
            if control:
                # a second handle of the same connection: nothing is set on it, its worker may be serving it by now
                with socket.socket(fileno=struct.unpack('i', control[0][2][:4])[0]) as client:
                    if found := _HOST.search(client.recv(HEAD, socket.MSG_PEEK | socket.MSG_DONTWAIT)):
                        return found[1].strip().lower()
        return None

    def help(self, me, has_loaded):
        """The connection that waits longest at a worker with work, where most wait first, if ``me``, who is free, may
        serve it: ``has_loaded(address)``, or the server is calm and many wait there."""
        queues = sorted(((self.waiting(lane), lane) for lane in range(self.size) if lane != me), reverse=True)
        for waiting, lane in queues:
            if not waiting:
                break
            if not self.busy_for(lane):
                continue        # takes it itself now
            many = waiting > QUEUE and self.calm()
            if not many and not ((address := self.first_address(lane)) and has_loaded(address)):
                continue
            if not (client := self.take(lane, me)):
                continue
            if many or ((address := self.address(client)) and has_loaded(address)):
                return client
            # somebody else took the one looked at, and this is another one
            if not self.give(client, lane, me):
                return client
        return None

    def take_over(self, me):
        """A connection that waits for somebody who is away, or None."""
        away = None
        for lane in range(self.size):
            if lane == me or not self.waiting(lane):
                continue
            if away is None:
                away = SOON if self.calm() else LONG
            if not self.is_open(lane) or self.busy_for(lane) >= away:
                if client := self.take(lane, me):
                    return client
        return None
