"""Standalone entry point; no platform credentials are required by the CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def default_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "RedNoteCreator"
    return Path.home() / ".local" / "share" / "RedNoteCreator"


def main() -> None:
    parser = argparse.ArgumentParser(prog="rednote-creator")
    subparsers = parser.add_subparsers(dest="command", required=True)
    serve = subparsers.add_parser("serve", help="运行本机创作者工作台")
    serve.add_argument("--port", type=int, default=18421)
    serve.add_argument("--data-dir", type=Path, default=default_data_dir())
    report = subparsers.add_parser("report", help="输出本地创作者报告 JSON")
    report.add_argument("--data-dir", type=Path, default=default_data_dir())
    args = parser.parse_args()
    if args.command == "serve":
        if not 1 <= args.port <= 65535:
            parser.error("--port 必须在 1 到 65535 之间")
        import uvicorn

        from rednote_creator.app import create_app

        uvicorn.run(create_app(args.data_dir), host="127.0.0.1", port=args.port, access_log=False)
    else:
        from rednote_creator.database import Database
        from rednote_creator.service import CreatorService

        db = Database(args.data_dir / "creator.db")
        try:
            db.initialize()
            print(json.dumps(CreatorService(db).state(), ensure_ascii=False, indent=2))
        finally:
            db.close()


if __name__ == "__main__":
    main()
