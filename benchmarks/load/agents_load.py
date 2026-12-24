# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Load test (D-096): N fictitious agents THROUGH THE FULL CHAIN (Traefik,
oauth2-proxy, gateway secret, app under seccomp, analyzer), each with its own
lab account (keycloak/lab/load-accounts.sh) and the extension's own token,
renewed silently as the extension does. All from one address, as behind a NAT.
Synthetic documents only, built at run time.

Modes:
  load   warm-up, then the average rate, then the peak (PEAK times the rate).
         Each agent: one prompt a minute (POST /api/v1/text/analyze) and one
         document every ten minutes: upload, state asked every second, every
         page preview at once (what the Documents tab does), review of
         --review seconds, generation, result previews, download. A document
         has 10 pages, 3 of them scanned; 1 in 25 has 50 pages, 1 in 50 has
         100 (30 % scanned too). An agent holding its quota of 3 documents
         waits before sending the next one (counted as "deferred"); a refused
         one is sent again after a minute (every refusal counted).
  worst  worst memory case at the configured caps: --parallel colour scans at
         300 dpi under review, large documents up to --pending-mb, then
         --parallel more scans analysed; near their end (their memory peak),
         the first ones are all generated at once and previews are asked.
  burst  --count ten-page documents at once, then all cancelled: threads and
         processes of `app` against its limit (pids).
  nat    the WEB interface (session cookie) at the average rate, then the
         peak, all agents from one address: refusals of Traefik's limits.

Events go to --out, one JSON line each (kind, status, seconds: never a
content nor an identity). report.py reads them with host_monitor.py's samples.

Usage: benchmarks/load/run.sh <mode> <output directory> [options]
"""

import argparse
import io
import json
import os
import random
import resource
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pymupdf
import requests
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "e2e"))
import e2e_extension_oidc as oidc
from e2e_documents_api import full_scan, padded_pdf

from obfusk8_client import BASE_URL, EXTENSION_ORIGIN, follow_analysis, login, read_accounts

DOCS = "/api/v1/documents"
QUOTA = 3  # MAX_PENDING_JOBS_PER_USER of the stack
RENEW_SECONDS = 200  # the extension's tokens live 300 s
RETRY_REFUSED_SECONDS = 60
POLL_SECONDS = 1.0  # ANALYSIS_POLL_MS of the Documents tab
FIRST = ["Camille", "Louise", "Hugo", "Nadia", "Karim", "Elise", "Marc", "Sophie", "Yanis", "Claire", "Paul", "Ines"]
LAST = ["Martin", "Bernard", "Moreau", "Lefebvre", "Garnier", "Faure", "Rousseau", "Blanchard", "Chevalier", "Perrin"]
FILLER = [
    "Le compte rendu fictif de la consultation est joint au dossier de suivi.",
    "Les observations de la semaine sont conformes au protocole du service.",
    "Un nouveau rendez-vous est proposé pour la poursuite de la prise en charge.",
    "Le traitement habituel est maintenu sans modification à ce jour.",
    "La demande a été transmise au secrétariat pour enregistrement.",
    "Aucune remarque particulière n'a été formulée pendant l'entretien.",
]


class Journal:
    def __init__(self, path: Path) -> None:
        self.out = path.open("a", encoding="utf-8")
        self.lock = threading.Lock()
        self.phase = "setup"

    def write(self, what: str, phase: str | None = None, **values: Any) -> None:
        line = json.dumps({"t": time.time(), "phase": phase or self.phase, "what": what, **values})
        with self.lock:
            self.out.write(line + "\n")
            self.out.flush()

    def enter(self, phase: str) -> None:
        self.phase = phase
        self.write("phase", generator_cpu=sum(resource.getrusage(resource.RUSAGE_SELF)[:2]))
        print(f"[{time.strftime('%H:%M:%S')}] {phase}", flush=True)


def sentence(rng: random.Random, number: int) -> str:
    """One line in four carries values to detect, as an ordinary letter."""
    if number % 4:
        return rng.choice(FILLER)
    name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    return rng.choice(
        [
            f"Patient : {name}, suivi en consultation.",
            f"Contact : {name}, 06 {rng.randint(10, 99)} {rng.randint(10, 99)} 56 78.",
            f"Courrier de Madame {name}, le {rng.randint(1, 28)}/0{rng.randint(1, 9)}/2025.",
            f"Adresse : {name.split(maxsplit=1)[0].lower()}.{name.split()[1].lower()}@example.org",
        ]
    )


def scanned_image(rng: random.Random, paper: Image.Image) -> bytes:
    """A page out of an office scanner: grayscale, 300 dpi, a light grain."""
    image = paper.copy()
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=44)
    for line in range(32):
        draw.text((200, 200 + 92 * line), sentence(rng, line), font=font, fill=25)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def mixed_pdf(rng: random.Random, pages: int, scans: list[bytes]) -> bytes:
    """`pages` pages, 3 in 10 scanned, the others with a text layer."""
    doc = pymupdf.open()
    for number in range(pages):
        page = doc.new_page(width=595, height=842)
        if number % 10 in (2, 5, 8):
            page.insert_image(page.rect, stream=rng.choice(scans))
        else:
            for line in range(32):
                page.insert_text((60, 70 + 22 * line), sentence(rng, line), fontsize=11)
    data: bytes = doc.tobytes()
    doc.close()
    return data


class Library:
    """Documents built before the load starts: the generator only sends."""

    def __init__(self) -> None:
        rng = random.Random(20261224)
        paper = Image.effect_noise((2480, 3508), 16).point(lambda v: 205 + v // 6)
        scans = [scanned_image(rng, paper) for _ in range(30)]
        self.short = [mixed_pdf(rng, 10, scans) for _ in range(20)]
        self.medium = [mixed_pdf(rng, 50, scans) for _ in range(2)]
        self.long = [mixed_pdf(rng, 100, scans) for _ in range(2)]
        self.prompts = [" ".join(sentence(rng, n) for n in range(12)) for _ in range(40)]
        self.count = 0
        self.lock = threading.Lock()
        sizes = [len(d[0]) / 2**20 for d in (self.short, self.medium, self.long)]
        print("documents (Mio) : " + ", ".join(f"{s:.1f}" for s in sizes), flush=True)

    def next(self) -> tuple[int, bytes]:
        with self.lock:
            self.count += 1
            number = self.count
        if number % 50 == 0:
            return 100, self.long[number // 50 % 2]
        if number % 25 == 0:
            return 50, self.medium[number // 25 % 2]
        return 10, self.short[number % 20]


class Agent:
    """One agent: its identity-provider session and its current token."""

    def __init__(self, config: dict[str, Any], user: str, password: str) -> None:
        self.config, self.user, self.password = config, user, password
        self.sso = requests.Session()
        self.lock = threading.Lock()
        self.places = threading.Semaphore(QUOTA)
        self.token, self.when = "", 0.0

    def headers(self) -> dict[str, str]:
        with self.lock:
            if time.monotonic() - self.when > RENEW_SECONDS:
                self._renew()
            return {"Origin": EXTENSION_ORIGIN, "Authorization": f"Bearer {self.token}"}

    def _renew(self) -> None:
        extra = {"prompt": "none"} if self.token else {}
        for _ in range(5):
            flow = oidc.Flow()
            location = oidc.authorize(self.sso, self.config, flow, self.user, self.password, **extra)
            if location is not None and "code=" in location:
                _, body = oidc.redeem(self.config, flow, location)
                if "access_token" in body:
                    self.token, self.when = body["access_token"], time.monotonic()
                    return
            extra = {}
            time.sleep(3)
        raise RuntimeError("sign-in failed five times")


def refused_by(answer: requests.Response) -> str:
    """The application answers JSON; Traefik's own refusals are plain text."""
    return "app" if answer.headers.get("content-type", "").startswith("application/json") else "edge"


class Load:
    def __init__(self, args: argparse.Namespace, journal: Journal, agents: list[Agent]) -> None:
        self.args, self.journal, self.agents = args, journal, agents
        self.stop = threading.Event()  # nothing new is sent
        self.end = threading.Event()  # reviews still open are cancelled
        self.opened = 0
        self.lock = threading.Lock()

    def request(self, session: requests.Session, agent: Agent, method: str, path: str, **kw: Any) -> requests.Response:
        for attempt in (1, 2):
            try:
                return session.request(
                    method, BASE_URL + path, headers=agent.headers(), timeout=600, allow_redirects=False, **kw
                )
            except requests.ConnectionError:
                # An idle connection the server closed: sent again once, as a browser does.
                self.journal.write("connection_error", path=path.rsplit("/", maxsplit=1)[-1][:12], attempt=attempt)
                if attempt == 2:
                    raise
        raise AssertionError

    def upload(self, session: requests.Session, agent: Agent, pages: int, data: bytes, phase: str) -> str | None:
        while True:
            started = time.monotonic()
            answer = self.request(session, agent, "POST", DOCS, files={"file": ("dossier.pdf", data)})
            self.journal.write(
                "upload", phase, status=answer.status_code, pages=pages, seconds=time.monotonic() - started,
                by=refused_by(answer),
            )  # fmt: skip
            if answer.status_code == 202:
                return str(answer.json()["job_id"])
            if self.stop.wait(RETRY_REFUSED_SECONDS):
                return None

    def analysed(self, session: requests.Session, agent: Agent, job: str) -> tuple[int, float]:
        """Status of the end of the analysis, and the seconds spent queued."""
        started, queued = time.monotonic(), 0.0
        while True:
            time.sleep(POLL_SECONDS)
            answer = self.request(session, agent, "GET", f"{DOCS}/{job}?progress=1")
            if answer.status_code == 429:
                self.journal.write("poll_refused", by=refused_by(answer))
                continue
            if answer.status_code != 200 or answer.json().get("state") != "analysing":
                return answer.status_code, queued
            if answer.json()["progress"]["queued"]:
                queued = time.monotonic() - started

    def previews(self, session: requests.Session, agent: Agent, path: str, pages: int, phase: str, what: str) -> None:
        """All pages asked at once, six connections (a browser's limit per host)."""
        started = time.monotonic()
        todo = list(range(pages))
        bad: list[int] = []

        def fetch() -> None:
            with requests.Session() as own:
                own.verify = session.verify
                while True:
                    try:
                        page = todo.pop(0)
                    except IndexError:
                        return
                    answer = self.request(own, agent, "GET", f"{path}/{page}")
                    if answer.status_code != 200:
                        bad.append(answer.status_code)

        threads = [threading.Thread(target=fetch) for _ in range(min(6, pages))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.journal.write(what, phase, pages=pages, seconds=time.monotonic() - started, refused=len(bad), statuses=bad)

    def document(self, agent: Agent, pages: int, data: bytes, phase: str) -> None:
        with requests.Session() as session:
            started = time.monotonic()
            job = self.upload(session, agent, pages, data, phase)
            if job is None:
                return
            with self.lock:
                self.opened += 1
                self.journal.write("open", documents=self.opened)
            try:
                accepted = time.monotonic()
                status, queued = self.analysed(session, agent, job)
                self.journal.write(
                    "ready", phase, status=status, pages=pages, queued=queued,
                    seconds=time.monotonic() - accepted, since_first_try=time.monotonic() - started,
                )  # fmt: skip
                if status != 200:
                    return
                self.previews(session, agent, f"{DOCS}/{job}/pages", pages, phase, "previews")
                if self.end.wait(self.args.review):
                    self.request(session, agent, "DELETE", f"{DOCS}/{job}")
                    return
                self.generate(session, agent, job, pages)
            finally:
                with self.lock:
                    self.opened -= 1

    def generate(self, session: requests.Session, agent: Agent, job: str, pages: int) -> None:
        phase, started = self.journal.phase, time.monotonic()
        done = self.request(session, agent, "POST", f"{DOCS}/{job}/finalize", json={})
        self.journal.write("generated", phase, status=done.status_code, pages=pages, seconds=time.monotonic() - started)
        if done.status_code == 200:
            shown = min(pages, int(done.json().get("preview_pages", pages)))
            self.previews(session, agent, f"{DOCS}/{job}/result/pages", shown, phase, "result_previews")
            result = self.request(session, agent, "GET", f"{DOCS}/{job}/result")
            self.journal.write("downloaded", phase, status=result.status_code)

    def guarded(self, agent: Agent, *args: Any) -> None:
        try:
            self.document(agent, *args)
        except Exception as exc:  # noqa: BLE001 - one lost document is a result of the test, counted by class
            self.journal.write("document_failed", error=type(exc).__name__)
        finally:
            agent.places.release()

    def every(self, period: float, factor: float, action: Any, rng: random.Random) -> None:
        """Calls `action` every `period` seconds (divided by `factor` during
        the peak), from a random offset; a late call does not shift the next."""
        due = time.monotonic() + rng.uniform(0, period)
        peak = False
        while not self.stop.wait(max(0.0, min(1.0, due - time.monotonic()))):
            if not peak and self.journal.phase == "peak":
                peak = True
                period /= factor
                due = min(due, time.monotonic() + rng.uniform(0, period))
            if time.monotonic() >= due:
                action()
                due += period

    def agent_documents(self, agent: Agent, library: Library, rng: random.Random) -> None:
        def send() -> None:
            waited = time.monotonic()
            while not agent.places.acquire(timeout=1):
                if self.stop.is_set():
                    return
            waited = time.monotonic() - waited
            if waited > 0.5:
                self.journal.write("deferred", seconds=waited)
            threading.Thread(target=self.guarded, args=(agent, *library.next(), self.journal.phase)).start()

        self.every(self.args.document_period, self.args.peak, send, rng)

    def agent_prompts(self, agent: Agent, library: Library, rng: random.Random) -> None:
        session = requests.Session()

        def send() -> None:
            phase, text, headers = self.journal.phase, rng.choice(library.prompts), agent.headers()
            started = time.monotonic()
            try:
                answer = session.post(
                    f"{BASE_URL}/api/v1/text/analyze", json={"text": text}, headers=headers, timeout=60
                )
            except requests.RequestException as exc:
                self.journal.write(
                    "prompt", phase, status=0, error=type(exc).__name__, seconds=time.monotonic() - started
                )
                return
            self.journal.write(
                "prompt", phase, status=answer.status_code, seconds=time.monotonic() - started, by=refused_by(answer)
            )

        self.every(self.args.prompt_period, self.args.peak, send, rng)

    def run(self) -> None:
        library = Library()
        for agent in self.agents:  # paced: the lab provider's limit is 300 requests a minute per address
            agent.headers()
            time.sleep(0.8)
        self.journal.enter("warmup")
        for number, agent in enumerate(self.agents):
            for role in (self.agent_documents, self.agent_prompts):
                rng = random.Random(f"{number}-{role.__name__}")
                threading.Thread(target=role, args=(agent, library, rng)).start()
        for phase, seconds in (
            ("warmup", self.args.warmup),
            ("average", self.args.average),
            ("peak", self.args.peak_seconds),
        ):
            if phase != "warmup":
                self.journal.enter(phase)
            time.sleep(seconds)
        self.journal.enter("drain")
        self.stop.set()
        time.sleep(self.args.drain)
        self.end.set()
        for thread in threading.enumerate():
            if thread is not threading.current_thread() and not thread.daemon:
                thread.join(300)
        self.journal.enter("done")


def fill(load: Load, session: requests.Session, agents: list[Agent], count: int) -> list[tuple[Agent, str]]:
    """At most `count` documents of 20 MiB under review, until one is refused."""
    filled: list[tuple[Agent, str]] = []
    data = padded_pdf(20)
    for agent in [agent for agent in agents for _ in range(QUOTA)][:count]:
        answer = load.request(session, agent, "POST", DOCS, files={"file": ("annexe.pdf", data)})
        if answer.status_code != 202:
            load.journal.write("fill_refused", status=answer.status_code, by=refused_by(answer))
            break
        filled.append((agent, str(answer.json()["job_id"])))
        load.analysed(session, *filled[-1])
    return filled


def worst(args: argparse.Namespace, journal: Journal, agents: list[Agent]) -> None:
    """Worst memory case; every step's time is written, the peak is read by host_monitor.py."""
    load = Load(args, journal, agents)
    heavy = full_scan(args.heavy_pages, 50 * 2**20)
    print(f"scan couleur : {args.heavy_pages} pages, {len(heavy) / 2**20:.1f} Mio", flush=True)
    session = requests.Session()
    half = args.parallel
    jobs: dict[int, str] = {}

    def analyse(index: int) -> None:
        with requests.Session() as own:
            job = load.upload(own, agents[index], args.heavy_pages, heavy, "worst")
            if job is None:
                return
            jobs[index] = job
            started = time.monotonic()
            status, _ = load.analysed(own, agents[index], job)
            journal.write("ready", status=status, pages=args.heavy_pages, seconds=time.monotonic() - started)

    def together(function: Any, indexes: range) -> list[threading.Thread]:
        threads = [threading.Thread(target=function, args=(i,)) for i in indexes]
        for thread in threads:
            thread.start()
        return threads

    journal.enter("worst_reviews")
    for thread in together(analyse, range(half)):
        thread.join()
    # Large documents under review, leaving room for the next scans, each counted twice while analysed.
    journal.enter("worst_fill")
    room = args.pending_mb - 2 * half * len(heavy) / 2**20 - half * 1.3 * len(heavy) / 2**20
    filled = fill(load, session, agents[2 * half :], max(0, int(room // 20.5)))
    print(f"documents de remplissage : {len(filled)} de 20 Mio", flush=True)
    journal.enter("worst_analyses")
    running = together(analyse, range(half, 2 * half))
    # The analyses hold the most memory at their end: generate from four fifths of their pages.
    reached = 0
    while reached < 0.8 * args.heavy_pages and any(thread.is_alive() for thread in running):
        time.sleep(2)
        # Each page is rendered by a child process that holds the document (EXT-95).
        for index in range(half):
            load.previews(session, agents[index], f"{DOCS}/{jobs[index]}/pages", 2, "worst", "previews")
        if half in jobs:
            state = load.request(session, agents[half], "GET", f"{DOCS}/{jobs[half]}?progress=1").json()
            reached = (
                state.get("progress", {}).get("page", 0) if state.get("state") == "analysing" else args.heavy_pages
            )
    journal.enter("worst_generations")

    def generate(index: int) -> None:
        with requests.Session() as own:
            started = time.monotonic()
            done = load.request(own, agents[index], "POST", f"{DOCS}/{jobs[index]}/finalize", json={})
            journal.write(
                "generated", status=done.status_code, pages=args.heavy_pages, seconds=time.monotonic() - started
            )

    generating = together(generate, range(half))
    while filled and any(thread.is_alive() for thread in generating):
        for agent, job in filled[:3]:
            load.previews(session, agent, f"{DOCS}/{job}/pages", 1, "worst", "previews")
        time.sleep(2)
    for thread in running + generating:
        thread.join()
    journal.enter("worst_after")
    for agent, job in filled + [(agents[i], jobs[i]) for i in range(half, 2 * half) if i in jobs]:
        load.request(session, agent, "DELETE", f"{DOCS}/{job}")
    time.sleep(5)
    journal.enter("done")


def burst(args: argparse.Namespace, journal: Journal, agents: list[Agent]) -> None:
    """Every place taken at once by ten-page documents: nearly all of them
    wait for their turn, each on its own thread of `app`; then all cancelled."""
    load = Load(args, journal, agents)
    library = Library()
    places = [agent for agent in agents for _ in range(QUOTA)][: args.count]
    for agent in agents:
        agent.headers()
        time.sleep(0.3)
    accepted = threading.Barrier(len(places), timeout=300)
    journal.enter("burst")

    def one(number: int, agent: Agent) -> None:
        with requests.Session() as session:
            started = time.monotonic()
            answer = load.request(session, agent, "POST", DOCS, files={"file": ("d.pdf", library.short[number % 20])})
            seconds = time.monotonic() - started
            journal.write("upload", status=answer.status_code, pages=10, seconds=seconds, by=refused_by(answer))
            accepted.wait()  # every place is taken
            time.sleep(10)
            if answer.status_code == 202:
                gone = load.request(session, agent, "DELETE", f"{DOCS}/{answer.json()['job_id']}")
                journal.write("web", step="cancel", status=gone.status_code)

    threads = [threading.Thread(target=one, args=pair) for pair in enumerate(places)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    time.sleep(5)
    journal.enter("done")


def nat(args: argparse.Namespace, journal: Journal, accounts: list[tuple[str, str]]) -> None:
    """The web interface: every agent uploads, looks at the previews and
    generates (the review time is cut short: only the rates matter here)."""
    sessions = []
    for user, password in accounts:
        sessions.append(login(user, password))
        time.sleep(1)
    library = Library()

    def one(session: requests.Session) -> None:
        def count(step: str, answer: requests.Response) -> bool:
            journal.write("web", step=step, status=answer.status_code)
            return answer.status_code < 400

        first = session.post(f"{BASE_URL}/api/detect", files={"file": ("d.pdf", library.short[0])}, timeout=300)
        if not count("detect", first):
            return
        page = follow_analysis(session, first)
        if not count("analysis", page):
            return
        job = page.text.split('name="job_id" value="', 1)[1][:32]
        for number in range(10):
            count("preview", session.get(f"{BASE_URL}/api/preview_image/{job}/{number}", timeout=60))
        time.sleep(20)
        done = session.post(f"{BASE_URL}/api/finalize", data={"job_id": job}, timeout=300)
        if not count("finalize", done):
            headers = {"X-Obfusk8-Action": "cancel", "Accept": "application/json"}
            count("cancel", session.post(f"{BASE_URL}/api/cancel/{job}", headers=headers, timeout=30))

    for phase, period in (("nat_average", 12.0), ("nat_peak", 12.0 / args.peak)):  # 50 agents, one document / 10 min
        journal.enter(phase)
        until = time.monotonic() + (args.nat_seconds if phase == "nat_average" else 90)
        threads: list[threading.Thread] = []
        while time.monotonic() < until:
            threads.append(threading.Thread(target=one, args=(sessions[len(threads) % len(sessions)],)))
            threads[-1].start()
            time.sleep(period)
        for thread in threads:
            thread.join()
    journal.enter("done")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["load", "worst", "burst", "nat"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--agents", type=int, default=50)
    parser.add_argument("--prompt-period", type=float, default=60)
    parser.add_argument("--document-period", type=float, default=600)
    parser.add_argument("--review", type=float, default=600)
    parser.add_argument("--peak", type=float, default=3)
    parser.add_argument("--warmup", type=float, default=630)
    parser.add_argument("--average", type=float, default=600)
    parser.add_argument("--peak-seconds", type=float, default=900)
    parser.add_argument("--drain", type=float, default=30)
    parser.add_argument("--parallel", type=int, default=3, help="worst: MAX_CONCURRENT_ANALYSES of the stack")
    parser.add_argument("--heavy-pages", type=int, default=50)
    parser.add_argument("--pending-mb", type=float, default=800, help="worst: MAX_PENDING_MB of the stack")
    parser.add_argument("--count", type=int, default=150, help="burst: documents at once")
    parser.add_argument("--nat-seconds", type=float, default=240, help="nat: average phase; the peak lasts 90 s")
    args = parser.parse_args()
    journal = Journal(args.out)
    accounts = [(user, password) for _, user, password in read_accounts()][: args.agents]
    try:
        if args.mode == "nat":
            nat(args, journal, accounts)
        else:
            config = oidc.discovery()
            agents = [Agent(config, *account) for account in accounts]
            if args.mode == "load":
                Load(args, journal, agents).run()
            else:
                {"worst": worst, "burst": burst}[args.mode](args, journal, agents)
    finally:
        # For check_tokens_not_logged.py, deleted right after: the end of every token segment used.
        fd = os.open(args.out.with_suffix(".fragments"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as out:
            for used in oidc.USED_TOKENS:
                out.writelines(s[-40:] + "\n" for s in used.split(".")[1:] if len(s) >= 16)
    return 0


if __name__ == "__main__":
    sys.exit(main())
