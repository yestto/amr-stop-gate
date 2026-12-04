# SPDX-License-Identifier: Apache-2.0

"""Local review workspace for verified AMR stopping evidence."""

import argparse
import json
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from typing import Annotated
from uuid import uuid4
from zipfile import ZipFile

from . import __version__
from .bag import digest
from .cli import attach_stopping_review, build_review, publish_output, verified_navigation, verified_review
from .release import release_state
from .retest import report as render_retest_plan
from .retest import retest_plan
from .source import MAX_TRACE_BYTES

REVIEW_ID = re.compile(r"[0-9a-f]{32}")
MAX_RECORDING_BYTES = 128 * 1024 * 1024
MAX_POLICY_BYTES = 64 * 1024


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_upload(upload, destination, limit):
    if upload.size is not None and upload.size > limit:
        raise ValueError("An input exceeds the workspace upload limit.")
    remaining = limit
    with destination.open("wb") as output:
        while chunk := upload.file.read(1024 * 1024):
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("An input exceeds the workspace upload limit.")
            output.write(chunk)


def reviewed_plan(case, bundle, review_version):
    plan_dir = case / "retest-plan"
    if not plan_dir.is_dir():
        return None
    plan = retest_plan(case / "snapshots/baseline", case / "snapshots/candidate", plan_dir / "catalog.json")
    with TemporaryDirectory(prefix=".amr-workspace-plan-") as folder:
        attach_stopping_review(plan, bundle, Path(folder))
    stored = load_json(plan_dir / "plan.json")
    if review_version == stored.get("tool_version") and review_version in {"0.3.0rc6", "0.4.0a1"}:
        plan["tool_version"] = review_version
    if (plan != stored
            or plan["stopping_review"]["result_sha256"] != digest(plan_dir / "stopping-result.json")
            or render_retest_plan(plan) != (plan_dir / "report.html").read_text(encoding="utf-8")):
        raise ValueError("The retest plan differs from the verified stopping review and snapshots.")
    return plan


def create_app(root, assets, demo=None, navigation=None, ledger=None, signers=None):
    from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    if (ledger is not None or signers is not None) and not (navigation and ledger and signers):
        raise ValueError("A navigation review, release ledger and allowed signers are required together")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    app = FastAPI(title="AMR Stop Gate workspace", version="1", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def check_comparison_request(request: Request, call_next):
        if request.method == "POST" and request.url.path == "/api/reviews":
            origin = request.headers.get("origin")
            if origin is not None and origin != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail": "Submit comparisons from this workspace."}, status_code=403)
            length = request.headers.get("content-length")
            if length and int(length) > 2 * (MAX_RECORDING_BYTES + MAX_TRACE_BYTES) + MAX_POLICY_BYTES + 1024 * 1024:
                return JSONResponse({"detail": "The files exceed the workspace upload limit."}, status_code=413)
        return await call_next(request)

    def local_case(review_id):
        if review_id == "demo" and demo is not None:
            return demo
        if REVIEW_ID.fullmatch(review_id):
            case = root / review_id
            if not case.is_symlink() and (case / "review.json").is_file():
                return case
        raise HTTPException(404, "Release review not found.")

    def summary(review_id, case):
        if review_id == "demo":
            metadata = case / "review.json"
            title = load_json(metadata)["title"] if metadata.is_file() else "Warehouse stop-zone change"
            return {"id": review_id, "title": title, "created_at": None, "example": True}
        metadata = load_json(case / "review.json")
        return {"id": review_id, "title": metadata["title"], "created_at": metadata["created_at"], "example": False}

    def verified_case(review_id):
        case = local_case(review_id)
        bundle = case / "stopping-review"
        try:
            result = verified_review(bundle)
            plan = reviewed_plan(case, bundle, result["tool_version"])
            metadata = summary(review_id, case)
        except (ValueError, OSError, KeyError, TypeError) as error:
            raise HTTPException(409, f"Evidence verification failed. {error}") from error
        return case, metadata, result, plan

    def evidence_paths(result):
        recording_paths = [filename for run in result["runs"].values() for filename in run["files_sha256"]]
        return ["report.html", "result.json", "policy.json", *recording_paths]

    def safe_file(case, relative):
        path = (case / relative).resolve()
        if not path.is_relative_to(case.resolve()) or not path.is_file():
            raise HTTPException(404, "Evidence file not found.")
        return path

    @app.get("/api/reviews")
    def list_reviews():
        reviews = [summary(case.name, case) for case in root.iterdir()
                   if REVIEW_ID.fullmatch(case.name) and not case.is_symlink() and (case / "review.json").is_file()]
        reviews.sort(key=lambda review: review["created_at"], reverse=True)
        if demo is not None:
            reviews.insert(0, summary("demo", demo))
        return {"reviews": reviews, "tool_version": __version__,
                "navigation_report": "/navigation/report.html" if navigation else None,
                "navigation_release": "/release-status" if ledger else None}

    @app.get("/api/reviews/{review_id}")
    def get_review(review_id: str):
        _, metadata, result, plan = verified_case(review_id)
        return {"review": metadata, "result": result, "retest": plan, "files": evidence_paths(result)}

    @app.post("/api/reviews", status_code=201)
    def compare_recordings(
        title: Annotated[str, Form(min_length=1, max_length=100)],
        baseline_build: Annotated[str, Form(min_length=1, max_length=180)],
        candidate_build: Annotated[str, Form(min_length=1, max_length=180)],
        baseline: Annotated[UploadFile, File()],
        candidate: Annotated[UploadFile, File()],
        policy: Annotated[UploadFile, File()],
        baseline_controller: Annotated[UploadFile | None, File()] = None,
        candidate_controller: Annotated[UploadFile | None, File()] = None,
    ):
        if not all(value.strip() for value in (title, baseline_build, candidate_build)):
            raise HTTPException(422, "Provide a review name and both build labels.")
        review_id = uuid4().hex
        try:
            with TemporaryDirectory(dir=root, prefix=".comparison-") as temporary:
                stage = Path(temporary)
                sources = {role: stage / f"{role}.mcap" for role in ("baseline", "candidate")}
                write_upload(baseline, sources["baseline"], MAX_RECORDING_BYTES)
                write_upload(candidate, sources["candidate"], MAX_RECORDING_BYTES)
                policy_path = stage / "policy.json"
                write_upload(policy, policy_path, MAX_POLICY_BYTES)
                case = stage / "case"
                builds = {"baseline": baseline_build.strip(), "candidate": candidate_build.strip()}
                controllers = {}
                for role, upload in (("baseline", baseline_controller), ("candidate", candidate_controller)):
                    if upload is not None:
                        controllers[role] = stage / f"{role}.csv"
                        write_upload(upload, controllers[role], MAX_TRACE_BYTES)
                build_review("compare", sources, builds, policy_path, case / "stopping-review", controllers=controllers)
                metadata = {"title": title.strip(), "created_at": datetime.now(timezone.utc).isoformat()}
                (case / "review.json").write_text(json.dumps(metadata), encoding="utf-8")
                publish_output(case, root / review_id)
        except (ValueError, TypeError) as error:
            raise HTTPException(422, str(error)) from error
        except OSError as error:
            raise HTTPException(500, "The workspace could not save the comparison.") from error
        return {"id": review_id}

    @app.get("/api/reviews/{review_id}/evidence/{filename:path}")
    def evidence_file(review_id: str, filename: str):
        case, _, result, _ = verified_case(review_id)
        if filename not in evidence_paths(result):
            raise HTTPException(404, "Evidence file not found.")
        path = safe_file(case, f"stopping-review/{filename}")
        if filename == "report.html":
            return FileResponse(path, headers={"Content-Security-Policy": "default-src 'none'; "
                                "script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'self'"})
        return FileResponse(path, filename=path.name)

    @app.get("/api/reviews/{review_id}/download")
    def download_review(review_id: str):
        case, _, result, plan = verified_case(review_id)
        names = [f"stopping-review/{name}" for name in evidence_paths(result)]
        if plan is not None:
            names += [f"retest-plan/{name}" for name in ("catalog.json", "plan.json", "report.html", "stopping-result.json")]
            names += [f"snapshots/{role}/{name}" for role, snapshot in plan["snapshots"].items() for name in snapshot]

        def archive_chunks():
            with TemporaryFile() as stream:
                with ZipFile(stream, "w") as archive:
                    for name in names:
                        archive.write(safe_file(case, name), name)
                stream.seek(0)
                while chunk := stream.read(1024 * 1024):
                    yield chunk

        return StreamingResponse(archive_chunks(), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="amr-review-{review_id}.zip"'})

    @app.get("/release-status", response_class=HTMLResponse)
    def signed_release():
        if ledger is None:
            raise HTTPException(404, "Release ledger is unavailable.")
        try:
            state = release_state(verified_navigation(navigation), ledger, signers)
        except (ValueError, OSError, KeyError, TypeError) as error:
            raise HTTPException(409, f"Release evidence verification failed. {error}") from error
        physical = "".join(
            f'<tr><th scope="row">{escape(test)}</th><td>{escape(row["status"])}</td>'
            f'<td>{escape(row.get("reviewer") or "Pending")}</td></tr>'
            for test, row in state["physical"].items()
        )
        approval = state["approval_evidence"]
        signed = (f'<p>{escape(approval["decision"])} signed at {escape(approval["utc"])} '
                  f'by {escape(approval["reviewer"])}<br>{escape(approval["comment"])}</p>'
                  if approval else "")
        return HTMLResponse(f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Nav2 release status</title>
<style>
body{{margin:3rem auto;max-width:52rem;padding:0 1.25rem;background:#f3f6f5;color:#172632;font:16px/1.6 system-ui}}
a{{color:#146458}} code{{overflow-wrap:anywhere}} table{{width:100%;border-collapse:collapse;background:white}}
th,td{{padding:.65rem;text-align:left;border-bottom:1px solid #d4dede}}
</style>
<a href="/navigation/report.html">Simulation report</a> · <a href="/">Review workspace</a>
<h1>Nav2 release status</h1>
<p>Simulation <strong>{escape(state["simulation"])}</strong> · Human approval <strong>{escape(state["approval"])}</strong></p>
<p>Reviewer · {escape(state["reviewer"] or "Pending")}<br>Evidence basis · <code>{state["basis_sha256"]}</code></p>
{signed}
<h2>Physical retests</h2>
<table><thead><tr><th>Check</th><th>Status</th><th>Reviewer</th></tr></thead><tbody>{physical}</tbody></table>
<p>{len(state["stale_records"])} stale signed statements · {len(state["fixture_records"])} fixture statements</p>
</html>""", headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'"})

    @app.get("/navigation/{filename:path}")
    def navigation_file(filename: str):
        if navigation is None:
            raise HTTPException(404, "Navigation review not configured.")
        try:
            result = verified_navigation(navigation)
        except (ValueError, OSError, KeyError, TypeError) as error:
            raise HTTPException(409, f"Navigation evidence verification failed. {error}") from error
        names = {"report.html", "result.json", *(f"captures/{name}" for name in result["inputs_sha256"])}
        for scenario in result["scenarios"]:
            for number, pair in enumerate(scenario["trials"], 1):
                for role, trial in pair.items():
                    names.update(f"captures/{scenario['id']}/{number}/{role}/{name}"
                                 for name in trial["files_sha256"])
        if result["stop_result"]:
            names.update(f"stopping/{name}" for name in evidence_paths(result["stop_result"]))
        if filename not in names:
            raise HTTPException(404, "Navigation evidence file not found.")
        path = safe_file(navigation, filename)
        if path.suffix == ".html":
            return FileResponse(path, headers={"Content-Security-Policy": "default-src 'none'; "
                                "script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'self'"})
        return FileResponse(path, filename=path.name)

    app.mount("/", StaticFiles(directory=assets, html=True), name="workspace")
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True, help="Path to the compiled web/dist directory")
    parser.add_argument("--workspace", type=Path, required=True, help="Directory for newly created reviews")
    parser.add_argument("--demo", type=Path, help="Optional verified demo directory")
    parser.add_argument("--navigation", type=Path, help="Navigation evidence bundle from compare-navigation")
    parser.add_argument("--release-ledger", type=Path, help="Read signed review statements from this ledger")
    parser.add_argument("--allowed-signers", type=Path, help="SSH allowed signers for release review")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        import uvicorn
        app = create_app(args.workspace, args.assets, args.demo.resolve() if args.demo else None,
                         args.navigation.resolve() if args.navigation else None,
                         args.release_ledger, args.allowed_signers)
    except ImportError:
        parser.error("Install the workspace dependencies with 'python -m pip install .[workspace]'.")
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    uvicorn.run(app, host="127.0.0.1", port=args.port)
