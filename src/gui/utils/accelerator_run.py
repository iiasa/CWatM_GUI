"""Run CWatM on IIASA's Accelerator (RUN CWATM > Run CWatM on Accelerator).

No Qt here. A port of the Tauri client's ``jobs.ts`` / ``jobStatus.ts`` /
``outputs.ts`` (branch ``tauri-client``, verified live there): the GUI dispatches a
"WKube" job that runs the headless CWatM image (``Dockerfile`` on branch
``cwatm-docker-image``) on a settings file that already lies **in an Accelerator
project** - the project is mounted as ``/mnt/wdrv`` inside the job, so no data is
copied. The job patches ``PathOut`` to its own folder under ``/mnt/wdrv/output/`` (the
only place Accelerator uploads results from), runs ``cwatm_model.py``, and prints
``@@CWATM_GUI:...@@`` markers that :func:`parse_job_log` reads back from the job's log.

Only the user's own Accelerator access token is used (``accelerator_auth``); nothing
about the GUI user is sent in the job. ``requests`` is imported lazily (fast-startup
rule).
"""

import base64
import json
import os
import re
import zlib

from src.gui.utils import accelerator_auth, accelerator_config

# Where the CWatM execution image is built from (Accelerator builds it on the first
# dispatch and caches it until the branch changes) - see the Dockerfile at the repo root.
IMAGE_SOURCE = {
    "repo_url": "https://github.com/iiasa/CWatM_GUI",
    "repo_branch": "cwatm-docker-image",
    "docker_filename": "Dockerfile",
}

DEFAULT_PROJECT = "cwatm-gui-dev"
DEFAULT_CORES = 1
DEFAULT_RAM_GB = 2
DEFAULT_STORAGE_GB = 5
DEFAULT_TIMEOUT_SECONDS = 3600
# how long Accelerator may wait for a free node and the image before it gives up - its
# job field ``build_timeout`` (``timeout`` above is the run time). Seconds assumed, like timeout.
DEFAULT_WAIT_SECONDS = 1800
# when the cluster drops a job before it starts (preempted, then no retry), the window
# dispatches a new one after this pause, at most this many times and within the wait above
RETRY_PAUSE_SECONDS = 60
MAX_ATTEMPTS = 5
# keep watching a little longer than the job's own timeout: build + queue time come first
POLL_GRACE_SECONDS = 10 * 60
POLL_INTERVAL_SECONDS = 8
_REQUEST_TIMEOUT = 60
_MAX_CHUNKS_PER_PAGE = 100          # the API's own maximum
_MAX_BACKWARD_PAGES = 20

_RESULT_RE = re.compile(r"@@CWATM_GUI:RESULT:(True|False):(None|[\d.eE+-]+)@@")
_FILE_ERROR_RE = re.compile(r"={5,}\s*CWATM FILE ERROR\s*={5,}\s*\n([\s\S]*?)\n\s*\n")
_OUTPUT_DIR_RE = re.compile(r"@@CWATM_GUI:OUTPUT_DIR:(\S+)@@")
_PROGRESS_RE = re.compile(r"@@CWATM_GUI:PROGRESS:(\d+(?:\.\d+)?)@@")
# the last "SomeError: message" line of a Python traceback, or a CWatM "Error 215: ..." line
_ERROR_LINE_RE = re.compile(r"^(?:\S+Z\s+)?((?:[A-Za-z_.]+(?:Error|Exception)|Error \d+):.*)$", re.M)


class AcceleratorRunError(Exception):
    """A readable failure (not logged in, not allowed, unreachable, bad answer)."""


# ---------------------------------------------------------------- paths and the job
def project_relative_path(project, path):
    """The settings file's path **inside the project**: ``inhale/x.ini``.

    Accepts what a user is likely to type or copy: ``cwatm-gui-dev/inhale/x.ini``,
    ``/mnt/wdrv/inhale/x.ini`` or the plain relative path."""
    p = (path or "").strip().replace("\\", "/")
    p = re.sub(r"^/mnt/wdrv/?", "", p)
    p = p.lstrip("/")
    if project and p.startswith(project + "/"):
        p = p[len(project) + 1:]
    return p


def wdrv_path_to_project_path(project, absolute_path):
    """``/mnt/wdrv/<rest>`` (inside the job) -> ``<project>/<rest>`` (project path)."""
    rest = re.sub(r"^/mnt/wdrv/?", "", absolute_path or "")
    return f"{project}/{rest}" if rest else project


def shell_double_quote(text):
    """``text`` as one double-quoted argument. Only backslash and ``"`` are escaped: a
    real newline must stay a real newline (the script is multi-line Python)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def job_script(project, settings_path="", content=None):
    """The Python the job runs: take the settings (the file from the mounted project, or
    ``content`` sent with the job), point PathOut at a job-unique folder, run
    ``cwatm_model.py`` on the patched copy. A failure before the model starts still
    prints the RESULT marker, so the GUI never waits for ever on a job that already died.

    ``content`` (the settings text open in the GUI) travels compressed inside the
    command - nothing has to be uploaded to the project first."""
    if content is not None:
        packed = base64.b64encode(zlib.compress(content.encode("utf-8"), 9)).decode("ascii")
        source = ["    import zlib, base64",
                  f"    content = zlib.decompress(base64.b64decode({json.dumps(packed)})).decode('utf-8')",
                  "    orig_path = 'the settings sent by the GUI'"]
    else:
        absolute = "/mnt/wdrv/" + project_relative_path(project, settings_path)
        source = [f"    orig_path = {json.dumps(absolute)}",
                  "    content = open(orig_path).read()"]
    return "\n".join([
        "import os, sys, re, runpy, time, traceback",
        "try:",
        *source,
        '    output_dir = f"/mnt/wdrv/output/run-{os.getpid()}-{int(time.time())}"',
        '    print(f"@@CWATM_GUI:OUTPUT_DIR:{output_dir}@@")',
        "    os.makedirs(output_dir, exist_ok=True)",
        '    patched = re.sub(r"(?m)^PathOut\\s*=.*$", f"PathOut = {output_dir}", content, count=1)',
        "    assert patched != content, 'No \"PathOut = ...\" line found to patch in ' + orig_path",
        '    patched_path = output_dir + "/settings_run.ini"',
        "    open(patched_path, 'w').write(patched)",
        '    sys.argv = ["cwatm_model.py", patched_path]',
        '    runpy.run_path("cwatm_model.py", run_name="__main__")',
        "except SystemExit:",
        "    raise",
        "except BaseException:",
        "    traceback.print_exc()",
        '    print("@@CWATM_GUI:RESULT:False:None@@")',
        "    sys.exit(1)",
    ])


def build_command(project, settings_path="", content=None):
    return "python -c " + shell_double_quote(job_script(project, settings_path, content))


def build_dispatch_payload(project, name, settings_path, timeout=DEFAULT_TIMEOUT_SECONDS,
                           cores=DEFAULT_CORES, ram=DEFAULT_RAM_GB,
                           storage=DEFAULT_STORAGE_GB, content=None,
                           wait=DEFAULT_WAIT_SECONDS):
    """The WKube dispatch body (the shape accli's JobDispatchModel produces)."""
    return {
        "is_holder_job": False,
        "build_only_task": False,
        "name": name,
        "execute_cluster": "WKUBE",
        "job_location": "acc_native_jobs.dispatch_wkube_task",
        "job_args": [],
        "job_kwargs": dict(IMAGE_SOURCE, command=build_command(project, settings_path, content),
                           build_timeout=wait),
        "required_cores": cores,
        "required_ram": ram,
        "required_storage_local": storage,
        "required_storage_workflow": storage,
        "job_secrets": {},
        "timeout": timeout,
        "ignore_duplicate_job": False,
        "free_node": False,
        "children": [],
    }


# ---------------------------------------------------------------- one .ini for both ways
_VALUE_LINE_RE = re.compile(r"^(?P<head>\s*[^#;\[=\s][^=]*=\s*)(?P<value>.*?)(?P<tail>\s*)$")


def to_job_paths(content, drive="W:"):
    """The settings text for the job: paths on the mounted drive (``W:\\CWatM-Earth\\x``) become
    ``/mnt/wdrv/CWatM-Earth/x``, and backslashes in a value with a ``$(...)`` placeholder
    (``$(PathMaps)\\settings\\a.xlsx``) become ``/`` - the job runs on Linux. So the same
    ``.ini`` runs locally on the mounted drive and on Accelerator. Comments and every other
    value stay as they are. Returns ``(new_content, number_of_lines_changed)``."""
    drive_re = re.compile(r"^" + re.escape(drive) + r"[\\/]*", re.IGNORECASE)
    out, changed = [], 0
    for line in content.split("\n"):
        cr = line.endswith("\r")
        body = line[:-1] if cr else line
        m = _VALUE_LINE_RE.match(body)
        new = body
        if m:
            value = m.group("value")
            v = value
            if drive_re.match(v):
                v = "/mnt/wdrv/" + drive_re.sub("", v).replace("\\", "/")
            elif "$(" in v and "\\" in v:
                v = v.replace("\\", "/")
            if v != value:
                new = m.group("head") + v + m.group("tail")
        if new != body:
            changed += 1
        out.append(new + ("\r" if cr else ""))
    return "\n".join(out), changed


def to_drive_paths(content, drive="W:"):
    """The reverse of :func:`to_job_paths` for a LOCAL run on the mounted drive:
    ``/mnt/wdrv/CWatM-Earth/x`` -> ``W:\\CWatM-Earth\\x`` in the values that start with it.
    Returns ``(new_content, number_of_lines_changed)``; comments and other values stay."""
    out, changed = [], 0
    for line in content.split("\n"):
        cr = line.endswith("\r")
        body = line[:-1] if cr else line
        m = _VALUE_LINE_RE.match(body)
        new = body
        if m and m.group("value").startswith("/mnt/wdrv"):
            rest = m.group("value")[len("/mnt/wdrv"):].lstrip("/")
            new = m.group("head") + drive + "\\" + rest.replace("/", "\\") + m.group("tail")
        if new != body:
            changed += 1
        out.append(new + ("\r" if cr else ""))
    return "\n".join(out), changed


def drive_path(value, mounted, drive="W:"):
    """One resolved settings value for a LOCAL read: ``/mnt/wdrv/CWatM-Earth/x`` ->
    ``W:\\CWatM-Earth\\x`` when the project is mounted as the drive (``mounted``), else the
    value unchanged. Settings written for Accelerator name their data ``/mnt/wdrv/...``;
    Show Basin, the mask and the checks read the files from the drive."""
    if mounted and isinstance(value, str) and (value == "/mnt/wdrv" or value.startswith("/mnt/wdrv/")):
        rest = value[len("/mnt/wdrv"):].lstrip("/")
        return drive + "\\" + rest.replace("/", "\\")
    return value


# ---------------------------------------------------------------- the job's log
def parse_job_log(log_text, project, job_completed):
    """Pure: what the job's log says. ``success`` is ``None`` while unresolved.
    ``job_completed`` (Accelerator's own signal) decides how a missing RESULT marker
    reads: still running, or a failure before any code ran (eviction, out of memory)."""
    # Accelerator may run the script again (a missing mount file is retried up to 12
    # times): the LAST output folder and the LAST result are the ones that count.
    out_dir = None
    dirs = _OUTPUT_DIR_RE.findall(log_text or "")
    if dirs:
        out_dir = wdrv_path_to_project_path(project, dirs[-1])
    marks = _PROGRESS_RE.findall(log_text or "")
    progress = float(marks[-1]) if marks else None     # the model's own percentage
    results = list(_RESULT_RE.finditer(log_text or ""))
    m = results[-1] if results else None
    if not m:
        lines = _ERROR_LINE_RE.findall(log_text or "") if job_completed else []
        return {"success": None if not job_completed else False,
                "last_discharge": None, "error": lines[-1].strip() if lines else None,
                "output_dir": out_dir, "progress": progress}
    success = m.group(1) == "True"
    discharge = None if m.group(2) == "None" else float(m.group(2))
    err = None
    if not success:
        errors = _FILE_ERROR_RE.findall(log_text)
        if errors:
            err = errors[-1].strip()
        else:
            lines = _ERROR_LINE_RE.findall(log_text)
            if lines:
                err = lines[-1].strip()
    return {"success": success, "last_discharge": discharge, "error": err,
            "output_dir": out_dir, "progress": progress}


def lost_reason(events):
    """Pure: a short reason when the cluster itself ended the job before it started - the job
    reached its backoff limit after being preempted (the status then stays 'preparing'
    forever) - else ``None``. ``events`` are the manifest's cluster events."""
    reasons = {str(e.get("reason", "")) for e in events or []}
    if "BackoffLimitExceeded" not in reasons:
        return None
    return "preempted by another job" if "Preempted" in reasons else "stopped by the cluster"


def summarize_events(events):
    """Cluster events as readable lines - the only clue for a failure before any code ran."""
    if not events:
        return None
    return "\n".join(f"{e.get('time', '')} {e.get('kind', '')}/{e.get('reason', '')}: "
                     f"{e.get('message', '')}" for e in events)


def pick_primary_source(sources):
    """The log source that carries the job's stdout (``wkube``), else the first stream."""
    streams = [s for s in sources or [] if s.get("kind") == "stream"]
    for s in streams:
        if s.get("name") == "wkube":
            return s["name"]
    return streams[0]["name"] if streams else None


# ---------------------------------------------------------------- the network
def _request(method, url, **kwargs):
    import requests

    try:
        token = accelerator_auth.get_access_token()
    except accelerator_auth.AcceleratorAuthError as exc:
        raise AcceleratorRunError(str(exc)) from exc
    headers = dict(kwargs.pop("headers", {}) or {})
    headers["x-authorization"] = token
    try:
        res = requests.request(method, url, headers=headers, timeout=_REQUEST_TIMEOUT, **kwargs)
    except requests.RequestException as exc:
        raise AcceleratorRunError(
            "Could not reach Accelerator - check your internet connection.") from exc
    if res.status_code in (401, 403):
        try:
            detail = res.json().get("detail")
        except ValueError:
            detail = None
        raise AcceleratorRunError(detail or "Not allowed for this Accelerator project.")
    if not res.ok:
        code = res.status_code
        raise AcceleratorRunError(f"Accelerator answered with an error (HTTP {code}).")
    return res


def dispatch(project, name, settings_path, timeout=DEFAULT_TIMEOUT_SECONDS, content=None):
    """Start the job; returns its Accelerator job id. ``content`` = the settings text to
    run instead of a file of the project."""
    if content is None and not project_relative_path(project, settings_path):
        raise AcceleratorRunError("Enter the settings file's path inside the project.")
    res = _request("POST", f"{accelerator_config.ATERM_BASE}/{project}/jobs/dispatch/",
                   json=build_dispatch_payload(project, name, settings_path, timeout,
                                               content=content))
    try:
        return str(res.json()["job_id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise AcceleratorRunError("Accelerator did not return a job id.") from exc


def _manifest(project, job_id, sources=None, before=None):
    params = {"limit": _MAX_CHUNKS_PER_PAGE}
    if sources:
        params["sources"] = sources
    if before:
        params["before"] = before
    return _request("GET", f"{accelerator_config.ATERM_BASE}/{project}/jobs/{job_id}/logs/",
                    params=params).json()


def fetch_job_log(project, job_id):
    """The job's current state: ``(parsed, log_text, job_completed)``."""
    import requests

    first = _manifest(project, job_id)
    source = pick_primary_source(first.get("sources"))
    completed = bool(first.get("job_completed"))
    if not source:
        empty = parse_job_log("", project, completed)
        empty["lost"] = lost_reason(first.get("events"))
        return empty, "", completed
    chunks = [c for c in first.get("chunks", []) if c.get("source") == source]
    before = first.get("before") if first.get("has_more_before") else None
    pages = 0
    while before and pages < _MAX_BACKWARD_PAGES:
        page = _manifest(project, job_id, sources=source, before=before)
        chunks = list(page.get("chunks", [])) + chunks
        before = page.get("before") if page.get("has_more_before") else None
        pages += 1
    chunks.sort(key=lambda c: c.get("seq", 0))
    texts = []
    for chunk in chunks:            # presigned URLs: no Accelerator header on these
        try:
            texts.append(requests.get(chunk["url"], timeout=_REQUEST_TIMEOUT).text)
        except requests.RequestException as exc:
            raise AcceleratorRunError("Could not read the job log.") from exc
    text = "".join(texts)
    parsed = parse_job_log(text, project, completed)
    if parsed["success"] is False and not parsed["error"] and completed:
        parsed["error"] = summarize_events(first.get("events"))
    parsed["lost"] = None if parsed["success"] is not None else lost_reason(first.get("events"))
    return parsed, text, completed


def max_polls(timeout=DEFAULT_TIMEOUT_SECONDS, interval=POLL_INTERVAL_SECONDS):
    """How many polls before giving up (the job's timeout plus the build/queue grace)."""
    return int((timeout + POLL_GRACE_SECONDS) / interval) + 1



# ---------------------------------------------------------------- the results
def list_folder(project, path):
    """One level of a project folder: ``(folders, files)`` as full project paths.
    ``path`` has no trailing slash (a trailing slash lists nothing)."""
    encoded = base64.b64encode(path.encode("utf-8")).decode("ascii")
    data = _request("GET", f"{accelerator_config.ATERM_BASE}/{project}/node-items/{encoded}/").json()
    folders = [n["absolute_node_name"] for n in data.get("nodes", [])]
    files = [(o["filename"], o.get("file_size") or 0) for o in data.get("objects", [])]
    return folders, files


def list_all_files(project, folder):
    """Every file below ``folder`` (recursive): ``[(project_path, size)]``."""
    out, todo = [], [folder.rstrip("/")]
    while todo:
        folders, files = list_folder(project, todo.pop())
        out.extend(files)
        todo.extend(folders)
    return out


def download_url(project, path):
    """A presigned, time-limited URL for one file (no Accelerator header on the GET)."""
    res = _request("GET", f"{accelerator_config.ATERM_BASE}/{project}/get-file-download-url/",
                   params={"filename": path}).json()
    return res if isinstance(res, str) else res.get("url")


def local_path(folder, root, path):
    """Where ``path`` (a project path below ``root``) is saved below the local ``folder``."""
    rel = path[len(root):].lstrip("/") if path.startswith(root) else os.path.basename(path)
    return os.path.join(folder, *rel.split("/"))


def download_file(project, path, destination, should_stop=lambda: False):
    """Save one project file; returns the number of bytes. The folder is created."""
    import requests

    url = download_url(project, path)
    if not url:
        raise AcceleratorRunError("Accelerator gave no download address.")
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    part = destination + ".part"
    total = 0
    try:
        with requests.get(url, stream=True, timeout=_REQUEST_TIMEOUT) as res:
            if not res.ok:
                code = res.status_code
                raise AcceleratorRunError(f"Download failed (HTTP {code}).")
            with open(part, "wb") as handle:
                for chunk in res.iter_content(1024 * 1024):
                    if should_stop():
                        raise AcceleratorRunError("Download stopped.")
                    handle.write(chunk)
                    total += len(chunk)
        os.replace(part, destination)
    except requests.RequestException as exc:
        raise AcceleratorRunError("Download interrupted - check your internet connection.") from exc
    finally:
        if os.path.exists(part):
            os.remove(part)
    return total
