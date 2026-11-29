"""Own the Windows fixture process tree, including the Python venv launcher."""

import ctypes as c
from ctypes import wintypes as w


class BasicLimits(c.Structure):
    _fields_ = [("process_time", c.c_int64), ("job_time", c.c_int64), ("flags", w.DWORD),
                ("min_working_set", c.c_size_t), ("max_working_set", c.c_size_t),
                ("active_processes", w.DWORD), ("affinity", c.c_size_t),
                ("priority", w.DWORD), ("scheduling", w.DWORD)]


class ExtendedLimits(c.Structure):
    _fields_ = [("basic", BasicLimits), ("io_counters", c.c_uint64 * 6),
                ("memory_limits_and_peaks", c.c_size_t * 4)]


kernel = c.WinDLL("kernel32", use_last_error=True)


def api(name, result, *args):
    function = getattr(kernel, name)
    function.argtypes, function.restype = args, result
    return function


create = api("CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)
configure = api("SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, w.LPVOID, w.DWORD)
assign = api("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
close = api("CloseHandle", w.BOOL, w.HANDLE)


class Job:
    def __enter__(self):
        self.handle = create(None, None)
        if not self.handle:
            raise c.WinError(c.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not configure(self.handle, 9, c.byref(limits), c.sizeof(limits)):
            error = c.WinError(c.get_last_error())
            close(self.handle)
            raise error
        return self

    def attach(self, process):
        # Popen already owns a stable process HANDLE. Reopening a recycled PID is unsafe.
        if not assign(self.handle, int(process._handle)):
            raise c.WinError(c.get_last_error())

    def __exit__(self, *_):
        if not close(self.handle):
            raise c.WinError(c.get_last_error())
