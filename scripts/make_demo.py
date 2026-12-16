#!/usr/bin/env python3
"""Record the demo video: real UI driven by Chromium, real data, voice-over + captions.

The video timeline is built from measured setup gaps so the narration, the
captions and the picture line up scene by scene.

Output: 03-데모/FEARLESS_ROOM_demo.mp4

    LD_LIBRARY_PATH=/workspace/work/libs/usr/lib/x86_64-linux-gnu python3 scripts/make_demo.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

from gtts import gTTS
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTROOT = os.path.dirname(ROOT)
DEMO = os.path.join(OUTROOT, "03-데모")
VO = os.path.join(DEMO, "vo")
PORT = 8772
W, H = 1600, 900
FONT = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
PAD = 0.18


def wait_server(url: str, timeout: float = 25.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url + "/api/meta", timeout=2)
            return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError("server did not start")


def dur(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", path], capture_output=True, text=True)
    return float(out.stdout.strip())


# ------------------------------------------------------------------ actions
def act_warroom(page):
    page.click('#tabs button[data-tab="warroom"]')
    page.wait_for_timeout(500)


def act_scout(page):
    page.click('#tabs button[data-tab="scout"]')
    page.wait_for_selector(".insight", timeout=10000)
    page.wait_for_timeout(600)


def scroll_to(page, text):
    loc = page.locator(f'.card:has-text("{text}")').first
    loc.scroll_into_view_if_needed()
    page.wait_for_timeout(400)


def act_scout_pools(page):
    scroll_to(page, "Champion pools by role")


def act_scout_ban(page):
    scroll_to(page, "Ban plan")


def act_scout_fearless(page):
    scroll_to(page, "Fearless Draft behaviour")


def act_ban_mode(page):
    page.click('#tabs button[data-tab="warroom"]')
    page.wait_for_timeout(500)
    page.click('#modeToggle button[data-mode="ban-us"]')
    page.wait_for_timeout(500)


def act_bans(page):
    for _ in range(2):
        btn = page.locator("#recList .rec .add").first
        if not btn.count():
            break
        btn.click()
        page.wait_for_timeout(900)


def act_pick_mode(page):
    page.click('#modeToggle button[data-mode="pick-us"]')
    page.wait_for_timeout(600)


def act_picks(page):
    for _ in range(4):
        btn = page.locator("#recList .rec .add").first
        if not btn.count():
            break
        btn.click()
        page.wait_for_timeout(900)


def act_game2(page):
    page.click('.series-strip .game-pill:nth-child(2)')
    page.wait_for_timeout(600)
    page.click('#modeToggle button[data-mode="pick-us"]')
    page.wait_for_timeout(700)


def act_game3(page):
    page.click('.series-strip .game-pill:nth-child(3)')
    page.wait_for_timeout(700)


def act_lab(page):
    page.click('#tabs button[data-tab="lab"]')
    page.wait_for_timeout(600)
    page.click('#labTable th[data-sort="win_rate"]')
    page.wait_for_timeout(700)


def act_science(page):
    page.click('#tabs button[data-tab="science"]')
    page.wait_for_selector("#scienceKpis .kpi", timeout=15000)
    page.wait_for_timeout(900)
    page.evaluate("window.scrollBy(0, 430)")
    page.wait_for_timeout(900)
    page.evaluate("window.scrollBy(0, 380)")
    page.wait_for_timeout(700)


def act_close(page):
    page.evaluate("window.scrollTo({top:0})")
    page.click('#tabs button[data-tab="warroom"]')
    page.wait_for_timeout(500)


SCENES = [
    ("intro", "FEARLESS ROOM — draft prep for pro League of Legends",
     "Draft prep still lives in spreadsheets. Fearless Room replaces them with a war room: two thousand four "
     "hundred sixty-six real pro games, LCK to Worlds, running offline.", act_warroom),
    ("scout", "Scout Report — the opponent, before you ban anything",
     "Pick an opponent and the scout report writes itself: T1's comfort picks, their ban priorities, "
     "and the bans rivals already spend on them.", act_scout),
    ("scout_pools", "Champion pools by role, with real counts",
     "Champion pools by role, every number carrying its sample size. No black box, no chat prompt.",
     act_scout_pools),
    ("scout_ban", "A ban plan a coach can audit",
     "The ban plan ranks what to deny first and prints why: share of role picks, win rate lift over their "
     "baseline, flex, and how thin their pool already is.", act_scout_ban),
    ("scout_fearless", "Fearless behaviour, game by game",
     "Then the part spreadsheets never show: how the opponent's win rate and champion pool move from game one "
     "to game five in a fearless series.", act_scout_fearless),
    ("warroom", "War Room — ban, pick, repeat",
     "Back in the war room, choose your side and series length. Ban mode proposes the highest value denials, "
     "and each suggestion explains itself.", act_ban_mode),
    ("bans", "Every ban carries its evidence",
     "Two clicks, two bans. Every suggestion prints the share and the win-rate lift, and the list re-ranks the "
     "moment the board changes.", act_bans),
    ("picks", "Our best available picks, not just the meta",
     "Switch to pick mode and the recommendations switch with it: our own pool, champions we win with that are "
     "still on the board, weighted by how contested they are.", act_pick_mode),
    ("picks2", "The series sheet builds itself",
     "The board fills in by role, the series sheet updates, and the whole plan exports as CSV and JSON.",
     act_picks),
    ("game2", "Game 2: the pool starts disappearing",
     "Now game two. In 2026 fearless is global: every champion either team picked is locked for both, greyed "
     "out of the pool and counted in the ledger, so you can watch the series shrink.", act_game2),
    ("game3", "Game 3: which role runs out first",
     "By game three the ledger answers the question coaches actually ask: which role runs out of champions first.",
     act_game3),
    ("lab", "Draft Lab — the meta, sortable",
     "Draft Lab keeps the whole meta table: contest, ban, pick, win rate and flex, across every league in the "
     "dataset.", act_lab),
    ("science", "Draft Science — the evidence tab",
     "Draft Science is the receipt: zero champion reuses in either direction, a leakage audit, five rolling "
     "blocks, calibration, and champion values with intervals. Team strength does most of the work.", act_science),
    ("close", "FEARLESS ROOM — offline, no API key, no account",
     "Fearless Room. Standard library Python, vanilla JavaScript, SQLite, and a PyCharm project you can open and run.",
     act_close),
]


def main() -> int:
    os.makedirs(VO, exist_ok=True)
    os.makedirs(DEMO, exist_ok=True)

    narr = []
    for i, (sid, cap, text, _) in enumerate(SCENES):
        path = os.path.join(VO, f"{i:02d}_{sid}.mp3")
        if not os.path.exists(path):
            gTTS(text, lang="en", tld="com").save(path)
        narr.append(dur(path))
        print(f"{sid:16s} narration {narr[-1]:5.2f}s")

    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py"), "--port", str(PORT)],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    timings, gaps = [], []
    try:
        wait_server(f"http://127.0.0.1:{PORT}")
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            ctx = browser.new_context(viewport={"width": W, "height": H},
                                      record_video_dir=os.path.join(DEMO, "raw"),
                                      record_video_size={"width": W, "height": H})
            page = ctx.new_page()
            page.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            page.wait_for_timeout(1500)
            t0 = time.monotonic()
            for i, (sid, cap, text, action) in enumerate(SCENES):
                gap_start = time.monotonic()
                action(page)
                start = time.monotonic()
                gaps.append(start - gap_start)
                target = start - t0 + narr[i] + PAD
                while time.monotonic() - t0 < target:
                    page.wait_for_timeout(120)
                timings.append({"id": sid, "caption": cap, "start": round(start - t0, 2),
                                "end": round(time.monotonic() - t0, 2), "gap": round(gaps[-1], 2)})
                print(f"scene {sid:16s} {timings[-1]['start']:6.2f} → {timings[-1]['end']:6.2f}")
            total = timings[-1]["end"]
            video = page.video.path()
            ctx.close()
            browser.close()
        print("raw:", video, "planned total", round(total, 2))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    json.dump(timings, open(os.path.join(DEMO, "scene-timings.json"), "w"), indent=1)

    # ---- narration track: silence(gap) + scene audio + pad, scene by scene ----
    def silence(seconds: float, path: str):
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                        "-t", f"{max(0.01, seconds):.2f}", "-c:a", "libmp3lame", "-b:a", "192k", path],
                       check=True, capture_output=True)

    silence(0.2, os.path.join(VO, "pre.mp3"))
    silence(PAD, os.path.join(VO, "pad.mp3"))
    listfile = os.path.join(VO, "concat.txt")
    with open(listfile, "w") as f:
        f.write(f"file '{os.path.join(VO, 'pre.mp3')}'\n")
        for i, (sid, *_r) in enumerate(SCENES):
            silence(gaps[i], os.path.join(VO, f"gap{i:02d}.mp3"))
            f.write(f"file '{os.path.join(VO, f'gap{i:02d}.mp3')}'\n")
            f.write(f"file '{os.path.join(VO, f'{i:02d}_{sid}.mp3')}'\n")
            f.write(f"file '{os.path.join(VO, 'pad.mp3')}'\n")
    vo = os.path.join(DEMO, "narration.mp3")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", listfile,
                    "-c:a", "libmp3lame", "-b:a", "192k", vo], check=True, capture_output=True)
    print("narration", round(dur(vo), 2), "video", round(total, 2))

    # ---- captions + lower third ----
    filters = []
    for t in timings:
        text = t["caption"].replace("'", "’").replace(":", "\\:").replace("%", "\\%")
        filters.append(
            f"drawtext=fontfile={FONT}:text='{text}':fontcolor=white:fontsize=30:"
            f"box=1:boxcolor=0x0b1220@0.85:boxborderw=14:x=40:y=h-88:"
            f"enable='between(t,{t['start']},{t['end']})'")
    filters.append(f"drawtext=fontfile={FONT}:text='FEARLESS ROOM':fontcolor=0x25e0b0:fontsize=22:"
                   f"x=w-215:y=h-34:enable='gt(t,2)'")
    vf = ",".join(filters)
    out = os.path.join(DEMO, "FEARLESS_ROOM_demo.mp4")
    subprocess.run([
        "ffmpeg", "-y", "-i", video, "-i", vo,
        "-filter_complex", f"[0:v]{vf}[v];[1:a]apad[a]",
        "-map", "[v]", "-map", "[a]", "-shortest", "-t", f"{total:.2f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out,
    ], check=True, capture_output=True)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration,size:stream=width,height,codec_name",
                            "-of", "json", out], capture_output=True, text=True)
    print(probe.stdout)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
