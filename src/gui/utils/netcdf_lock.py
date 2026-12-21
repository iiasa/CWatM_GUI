"""One lock for reading NetCDF files in the GUI process.

The HDF5 library under netCDF4 / xarray is **not thread-safe**: two threads inside it at
the same time corrupt its state and crash the whole process (an access violation in
``hdf5.dll``, or a heap corruption in ``ntdll.dll``). After a settings file is loaded,
several reads overlap: the background mask build (``ups.nc`` + CWatM's basin routine), the
meteo-forcing coverage read, Show Basin's load - and the small map's approximate basin
(the bundled 30 arcmin grid), read in the GUI thread while the build still runs.

Rule: every NetCDF read **off the GUI thread** runs inside ``with NETCDF_LOCK:``; a read
**in the GUI thread** must never wait for it (a build can take minutes) - it uses
``try_netcdf()`` and does without the data when the lock is busy. Re-entrant, so a
function that already holds it may call another one that takes it."""
import threading

NETCDF_LOCK = threading.RLock()


class try_netcdf:
    """``with try_netcdf() as ok:`` - ``ok`` is True when the lock was free (and is now
    held until the block ends), False when another thread is reading NetCDF."""

    def __enter__(self):
        self._held = NETCDF_LOCK.acquire(blocking=False)
        return self._held

    def __exit__(self, *exc):
        if self._held:
            NETCDF_LOCK.release()
        return False
