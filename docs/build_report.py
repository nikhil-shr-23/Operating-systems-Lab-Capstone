"""Developer tool: build docs/REPORT.pdf (disk scheduling simulator report) from real simulator output.

Run `./run.sh analyze` and `./run.sh test` first.  Needs matplotlib and Google Chrome (headless print).
"""
import base64
import csv
import html
import io
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ.setdefault("OSRM_LOG_FILE", os.path.join(BASE, "logs", "report.log"))
from modules import disk, disk_extra as dx                      # noqa: E402

import matplotlib                                               # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt                                 # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
BLUE, BLACK, LIGHT = "#1f4e9c", "#111111", "#a9bfe3"
Q, HEAD, SIZE = [98, 183, 37, 122, 14, 124, 65, 67], 53, 200
ARR = "0 5 10 20 30 40 50 60"
e = html.escape


def fig_png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=BLACK, labelsize=8)
    ax.grid(axis="y", color="#dddddd", lw=0.6)
    ax.set_axisbelow(True)


def figure(b64, caption, width="88%"):
    return '<figure><img src="data:image/png;base64,%s" style="width:%s"><figcaption>%s</figcaption></figure>' % (
        b64, width, e(caption))


def tbl(headers, body, cls=""):
    h = "".join("<th>%s</th>" % e(str(x)) for x in headers)
    b = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % e(str(c)) for c in r) for r in body)
    return '<table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>' % (cls, h, b)


def sec(n, title, body):
    return "<section><h2><span>%s</span> %s</h2>%s</section>" % (n, e(title), body)


def charts(results):
    names = [r.algo for r in results]
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    best = min(r.total for r in results)
    bars = ax.bar(names, [r.total for r in results], color=[BLUE if r.total == best else BLACK for r in results])
    for b, r in zip(bars, results):
        ax.text(b.get_x() + b.get_width() / 2, r.total + 8, r.total, ha="center", fontsize=8, color=BLACK)
    ax.set_ylabel("Total head movement (cylinders)", fontsize=8)
    style(ax)
    bar = fig_png(fig)

    fig, axes = plt.subplots(2, 3, figsize=(7.2, 4.6), sharex=True)
    for ax, r in zip(axes.flat, results):
        ys = list(range(len(r.path)))
        ax.plot(r.path, ys, color=BLUE, lw=1.4, marker="o", ms=3, mfc=BLACK, mec=BLACK)
        ax.invert_yaxis()
        ax.set_title("%s  (%d)" % (r.algo, r.total), fontsize=9, color=BLACK)
        ax.set_xlim(0, SIZE - 1)
        ax.tick_params(labelsize=7)
        ax.grid(color="#e3e3e3", lw=0.5)
    fig.supxlabel("Cylinder", fontsize=8)
    fig.supylabel("Service step", fontsize=8)
    fig.tight_layout()
    paths = fig_png(fig)

    with open(os.path.join(BASE, "outputs", "random_experiment.csv"), newline="") as fh:
        rows = list(csv.reader(fh))
    xs = [int(h.split("=")[1]) for h in rows[0][1:]]
    fig, ax = plt.subplots(figsize=(6.4, 3.0))
    shades = ["#000000", "#1f4e9c", "#555555", "#5b84c4", "#888888", "#a9bfe3"]
    for r, c, ls in zip(rows[1:], shades, ["-", "-", "--", "--", ":", ":"]):
        ax.plot(xs, [float(v) for v in r[1:]], label=r[0], color=c, ls=ls, lw=1.6, marker="o", ms=3)
    ax.set_xlabel("Queue length", fontsize=8)
    ax.set_ylabel("Mean head movement", fontsize=8)
    ax.legend(fontsize=7, ncol=3, frameon=False)
    style(ax)
    return bar, paths, fig_png(fig), rows


def main():
    results = disk.compare_disk(Q, HEAD, SIZE, "up", quiet=True)
    fair = dx.compare_fairness(Q, HEAD, SIZE, "up", "linear")
    real = dx.compare_fairness(Q, HEAD, SIZE, "up", "realistic")
    timed = dx.parse_timed(Q, ARR, SIZE)
    online = dx.compare_online(timed, HEAD, SIZE, "up")
    bar, paths, line, exp = charts(results)
    t = open(os.path.join(BASE, "outputs", "test_results.txt")).read()
    n_tests = re.search(r"Ran (\d+) tests", t).group(1)
    if "OK" not in t.splitlines()[-1]:
        sys.exit("Tests are not passing; fix them before building the report.")
    best = min(results, key=lambda r: r.total)

    cover = """<div class="cover"><h1>Project Report</h1>
    <table class="bw"><tr><th>Name</th><td>Nikhil Sharma</td></tr>
    <tr><th>Roll No</th><td>2401010084</td></tr>
    <tr><th>Submitted to</th><td>Naseer Syed Ahmed Sir</td></tr>
    <tr><th>Course Code</th><td>ENCS303</td></tr></table></div>"""

    algo = tbl(["Algorithm", "Idea", "Strength", "Weakness"], [
        ["FCFS", "Serve in arrival order", "Fair, simple", "Long, zig-zag seeks"],
        ["SSTF", "Nearest request next", "Lowest movement", "Can starve far requests"],
        ["SCAN", "Sweep to disk edge, reverse", "No starvation", "Travels to the edge needlessly"],
        ["C-SCAN", "Sweep one way, jump back", "Uniform waits", "Return jump counts as movement"],
        ["LOOK", "SCAN, turn at last request", "Less travel than SCAN", "Edge cylinders wait longer"],
        ["C-LOOK", "C-SCAN, jump to farthest request", "Uniform and efficient", "Slightly more complex"]])
    main_t = tbl(["Algorithm", "Total movement", "Avg seek", "Head path"],
                 [[r.algo, r.total, "%.2f" % r.avg_seek, " &rarr; ".join(map(str, r.path)).replace("&rarr;", "→")]
                  for r in results])
    fair_t = tbl(["Algorithm", "Mean wait (ms)", "Max wait (ms)", "Std dev", "Jain index", "Max wait, realistic (ms)"],
                 [[f.algo, "%.1f" % f.mean, "%.1f" % f.worst, "%.1f" % f.stdev, "%.3f" % f.jain, "%.1f" % g.worst]
                  for f, g in zip(fair, real)])
    on_t = tbl(["Algorithm", "Movement", "Finish tick", "Mean wait", "Max wait", "Req / 100 ticks"],
               [[r.algo, r.movement, r.end_time, "%.1f" % r.mean_wait, r.max_wait, "%.2f" % r.throughput]
                for r in online])
    exp_t = tbl(exp[0], exp[1:])

    body = [
        sec(1, "Introduction", """<p>The disk is the slowest part of a computer: before any data can be read, the
        read/write head must <b>seek</b> to the right cylinder. When many requests are queued, the order in which the
        operating system serves them decides how far the head travels and how long each process waits. This project is
        a Python simulator that implements six classic disk-scheduling algorithms, measures them, and visualises how the
        head moves.</p><ul><li>Implement FCFS, SSTF, SCAN, C-SCAN, LOOK and C-LOOK.</li>
        <li>Compare total head movement, average seek and seek time on any workload.</li>
        <li>Go beyond totals: fairness (starvation), realistic seek times and requests that arrive over time.</li></ul>"""),
        sec(2, "Algorithms", algo + "<p class=n>Conventions used: SCAN and C-SCAN go to the physical edge of the disk "
            "before turning; LOOK and C-LOOK stop at the last request; return jumps are counted as head movement; a "
            "request exactly at the head belongs to the current direction.</p>"),
        sec(3, "Design and implementation", """<p>The program is written in Python using only the standard library
        (matplotlib is optional, for charts). Each algorithm builds the <i>path</i> of cylinders the head visits; total
        movement is the sum of absolute differences along that path.</p>""" + tbl(["Component", "Role"], [
            ["modules/disk.py", "The six algorithms, result type, random experiment"],
            ["modules/disk_extra.py", "Seek-time models, fairness metrics, online simulation, JSON export"],
            ["modules/validation.py", "Input checking with friendly error messages"],
            ["modules/reporting.py", "Tables, ASCII head visualiser, CSV, charts, analysis report"],
            ["scripts/*.sh", "Bash helpers (random workloads, system info, log summary) called via subprocess"],
            ["main.py / run.sh", "Interactive menu and command-line interface"],
            ["tests/test_disk.py", "%s unit tests" % n_tests]])),
        sec(4, "Worked example", """<p>Queue <code>98 183 37 122 14 124 65 67</code>, head at 53, disk of 200 cylinders,
        initial direction up. This is the standard textbook workload.</p>""" + main_t +
            figure(bar, "Total head movement per algorithm (best highlighted in blue).") +
            figure(paths, "Head path of each algorithm: cylinder on the x-axis, service step downward.", "96%") +
            "<p>%s needs only %d cylinders against %d for FCFS, a reduction of %.0f%%.</p>" % (
                best.algo, best.total, results[0].total, 100 * (1 - best.total / results[0].total))),
        sec(5, "Additional features", """<h3>5.1 Fairness and seek-time models</h3>
        <p>All requests are queued at t = 0 and each request's waiting time is recorded. A large maximum wait signals
        starvation risk; <b>Jain's index</b> (1.0 = perfectly even) summarises how evenly waits are spread. The
        <i>realistic</i> model uses seek time = 1 ms settle + 0.2·&radic;distance instead of a flat 1 ms per cylinder, so many short
        seeks cost relatively more.</p>""" + fair_t + """<h3>5.2 Online simulation</h3>
        <p>Requests arrive over time (arrival ticks <code>%s</code>); the head moves one cylinder per tick and may
        only use requests that have already arrived. When every request arrives at t = 0 the results match the offline
        totals, which is verified by a test.</p>""" % ARR + on_t + """<h3>5.3 Export and tooling</h3>
        <p>Every result can be exported to JSON (<code>main.py export</code>), and random workloads are generated by a
        seeded Bash script so experiments are repeatable.</p>"""),
        sec(6, "Random-workload experiment", """<p>Mean total head movement over 200 random queues per point (seeded), for
        queue lengths 5 to 80 on a 200-cylinder disk.</p>""" + exp_t +
            figure(line, "Mean head movement versus queue length.")),
        sec(7, "Testing", "<p>%s unit tests pass. They cover the textbook totals for all six algorithms in both "
            "directions, edge cases (empty queue, duplicates, requests at the head or disk edge), input validation, "
            "the Bash integration, and the new fairness, online and export features.</p>" % n_tests),
        sec(8, "Observations and conclusion", """<ul>
        <li><b>SSTF</b> gives the lowest movement and the lowest maximum wait on this workload, and stays flat as the queue
        grows; its weakness is that a steady stream of nearby requests can starve a distant one.</li>
        <li><b>FCFS</b> has the most even waits (highest Jain index) yet its movement grows almost linearly with queue length.</li>
        <li><b>LOOK / C-LOOK</b> always move less than SCAN / C-SCAN because they do not visit empty edges.</li>
        <li>As the queue grows, SCAN-family movement flattens towards one or two sweeps of the disk, and unlike SSTF they
        guarantee every request is eventually served, so they suit heavily loaded systems.</li>
        <li>No single algorithm wins on every measure: the choice trades throughput against fairness.</li></ul>
        <p>The simulator makes these trade-offs measurable and visible rather than just theoretical.</p>"""),
        sec(9, "How to run", tbl(["Command", "Purpose"], [
            ["./run.sh menu", "Interactive menu"], ["./run.sh demo", "Run everything non-interactively"],
            ["./run.sh analyze", "Tables, CSVs, charts, analysis report"], ["./run.sh test", "Run the unit tests"],
            ["python3 main.py fairness", "Fairness metrics"], ["python3 main.py online", "Timed-arrival simulation"],
            ["python3 main.py export", "Save results as JSON"]])),
    ]
    css = """@page { size: A4; margin: 16mm 15mm; }
    body { font: 10.5pt/1.5 "Helvetica Neue", Arial, sans-serif; color: #111; }
    .cover { height: 255mm; display: flex; flex-direction: column; justify-content: center; page-break-after: always; }
    .cover h1 { font: 600 22pt Georgia, serif; text-align: center; margin: 0 0 18mm; letter-spacing: .5px; }
    table.bw { width: 80%; margin: 0 auto; border: 1.5px solid #000; font-size: 13pt; }
    table.bw th, table.bw td { border: 1.5px solid #000; padding: 11px 16px; background: #fff; color: #000; }
    table.bw th { width: 38%; text-align: left; }
    .head { border-bottom: 3px solid #1f4e9c; padding-bottom: 6px; margin-bottom: 10px; }
    .head b { font-size: 18pt; } .head small { color: #1f4e9c; display: block; }
    h2 { font-size: 14pt; color: #111; margin: 18px 0 6px; border-bottom: 1.5px solid #1f4e9c; padding-bottom: 2px; }
    h2 span { color: #fff; background: #1f4e9c; padding: 0 7px; border-radius: 3px; margin-right: 6px; }
    h3 { font-size: 11pt; color: #1f4e9c; margin: 12px 0 4px; }
    table { border-collapse: collapse; width: 100%; font-size: 9pt; margin: 8px 0; break-inside: avoid; }
    table:not(.bw) th { background: #1f4e9c; color: #fff; text-align: left; padding: 4px 7px; }
    table:not(.bw) td { padding: 3px 7px; border-bottom: 1px solid #c9d4e8; }
    table:not(.bw) tr:nth-child(even) td { background: #f1f5fb; }
    figure { margin: 8px 0; text-align: center; break-inside: avoid; }
    figcaption { font-size: 8.5pt; color: #444; } code { background: #eef2f9; padding: 0 3px; font-size: 9pt; }
    .n { font-size: 9.5pt; color: #333; } section { break-inside: auto; } li { margin: 2px 0; }
    .rule { color: #1f4e9c; }"""
    head = '<div class="head"><b>Disk Scheduling Simulator</b><small>ENCS303 &middot; Nikhil Sharma &middot; 2401010084</small></div>'
    doc = "<!doctype html><meta charset=utf-8><title>Disk Scheduling Simulator Report</title><style>%s</style>%s%s%s" % (
        css, cover, head, "".join(body))
    src = os.path.join(BASE, "docs", "REPORT.html")
    pdf = os.path.join(BASE, "docs", "REPORT.pdf")
    open(src, "w", encoding="utf-8").write(doc)
    subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer", "--print-to-pdf=" + pdf,
                    "file://" + src], check=True, capture_output=True)
    print("Wrote", pdf)


if __name__ == "__main__":
    main()
