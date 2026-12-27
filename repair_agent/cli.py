"""Command line: python -m repair_agent.cli --help"""

import argparse
import logging
import sys

from rich.console import Console
from rich.table import Table

from . import calls, day, mongo, phone, setup
from . import postgres as pg
from .config import settings

console = Console()


def show_schedule() -> None:
    table = Table(title=f"Schedule for {settings().day():%A %d %B %Y}")
    for column in ("Technician", "Slot", "Status", "Visit", "Customer", "Appliance", "Reason"):
        table.add_column(column, overflow="fold")
    for row in pg.schedule_for(settings().day()):
        keys = ("technician", "slot", "slot_status", "visit", "customer", "appliance", "reason")
        table.add_row(*(row[k] or "" for k in keys))
    console.print(table)


def show_cases() -> None:
    table = Table(title="Open cases for a human")
    for column in ("Case", "Customer", "Code", "Urgency", "Slot on hold", "Reason"):
        table.add_column(column, overflow="fold")
    for case in mongo.human_cases():
        human = case["human"]
        table.add_row(case["_id"], case["customer"], human["code"], human["urgency"],
                      "yes" if human["blocking"] else "no", case["reason"])  # fmt: skip
    console.print(table)


def chat(visit_id: str) -> None:
    """Play the customer in the terminal."""
    call = calls.new_live_call(visit_id)
    turn = calls.after_live_turn(calls.start_call(call))
    console.print("[dim]Type key:1, silence, hangup, no_answer, or just talk (Hindi or English)[/]")
    while not turn["done"]:
        console.print(f"[bold]Agent:[/] {turn['say']}")
        turn = calls.continue_live_call(call.call_id, *calls.parse_action(input("You: ").strip()))
    console.print(f"[bold]Agent:[/] {turn['say']}\n[green]Outcome: {turn['outcome']}[/]")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Hindi must survive a Windows pipe
    parser = argparse.ArgumentParser(prog="repair-agent")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup", help="create tables; load mock data if the database is empty")
    commands.add_parser("reset", help="delete all results and reload the mock data")
    commands.add_parser("run-day", help="call everyone, decide, fill slots, stop for human review")
    commands.add_parser("schedule", help="show the schedule by technician")
    commands.add_parser("cases", help="show cases sent to a human")
    resolve = commands.add_parser("resolve", help="decide a case")
    resolve.add_argument("case_id")
    resolve.add_argument("action", choices=["confirm", "move", "release", "close"])
    resolve.add_argument("--day", default="")
    resolve.add_argument("--slot", default="")
    resolve.add_argument("--note", default="")
    for name, text in (("chat", "talk to the agent as the customer of a visit"),
                       ("phone", "ring TWILIO_TEST_NUMBER about a visit")):  # fmt: skip
        commands.add_parser(name, help=text).add_argument("visit_id")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    if args.command == "setup":
        setup.create_all()
        if not pg.query("SELECT 1 FROM visits LIMIT 1"):
            setup.reset_all()
    elif args.command == "reset":
        setup.reset_all()
    elif args.command == "run-day":
        result = day.run_day(settings().day())
        show_schedule()
        show_cases()
        if result["waiting_for_human"]:
            console.print("Paused: held visits need a human. Use the resolve command.")
    elif args.command == "schedule":
        show_schedule()
    elif args.command == "cases":
        show_cases()
    elif args.command == "resolve":
        answer = {k: getattr(args, k) for k in ("case_id", "action", "note", "day", "slot")}
        day.resolve(settings().day(), answer)
        show_schedule()
    elif args.command == "chat":
        chat(args.visit_id)
    elif args.command == "phone":
        console.print(f"Calling. Call id {phone.call_phone(args.visit_id)}")


if __name__ == "__main__":
    main()
