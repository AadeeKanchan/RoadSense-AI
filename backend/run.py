import argparse
import os
from app import create_app
from app.services import create_user_account, seed_bhopal_sample_dataset

app = create_app()


def main():
    parser = argparse.ArgumentParser(description="RoadSense AI Backend Runner & CLI")
    subparsers = parser.add_subparsers(dest="command")

    admin_cmd = subparsers.add_parser(
        "create-admin", help="Create a local administrator account"
    )
    admin_cmd.add_argument("--name", default=os.getenv("ADMIN_NAME", "System Administrator"))
    admin_cmd.add_argument("--email", default=os.getenv("ADMIN_EMAIL", "admin@roadsense.local"))
    admin_cmd.add_argument("--password", default=os.getenv("ADMIN_PASSWORD"))

    subparsers.add_parser(
        "seed-demo", help="Load Bhopal demonstration dataset (marked as sample data)"
    )

    serve_cmd = subparsers.add_parser("serve", help="Run Flask development server")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=5000)

    args = parser.parse_args()

    if args.command == "create-admin":
        if not args.password or len(args.password) < 8:
            raise SystemExit(
                "Error: Provide --password (min 8 chars) or set ADMIN_PASSWORD in .env."
            )
        with app.app_context():
            user, created = create_user_account(
                name=args.name,
                email=args.email,
                password=args.password,
                role="ADMIN",
            )
            if created:
                print(f"Created ADMIN account: {user.email}")
            else:
                print(f"Account already exists: {user.email} (role: {user.role})")
    elif args.command == "seed-demo":
        with app.app_context():
            res = seed_bhopal_sample_dataset()
            print(res["message"])
    else:
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", 5000)
        debug = os.getenv("FLASK_ENV", "development") == "development"
        app.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    main()
