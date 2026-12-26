"""Reviewer screen: a small web page served by the engine (Starlette).

L1 works a green and red worksheet per loan, opens each cited page, agrees or overrides with a reason and
edits the memo; L2 checks and signs or returns; the team that made the loan answers defects on its own page.
Every action calls the same engine methods as the command line, so the findings store stays the record.
Local use: the person's name and role come from the form (dummy). In Azure this sits behind Entra sign-in.
"""
from __future__ import annotations

import html
import json
from datetime import date

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route

from mqc.engine.memo import latest as latest_memo

CSS = """body{font-family:system-ui,sans-serif;margin:24px;max-width:1100px;color:#1f2328}
table{border-collapse:collapse;width:100%;margin:12px 0}td,th{border-bottom:1px solid #d0d7de;padding:6px 8px;
text-align:left;vertical-align:top;font-size:14px}th{background:#f6f8fa}.pass{color:#1a7f37}.fail{color:#cf222e;
font-weight:600}.needs_review{color:#9a6700;font-weight:600}.not_applicable{color:#6e7781}.cured{color:#1a7f37}
.dot{display:inline-block;width:10px;height:10px;border-radius:5px;margin-right:6px}.g{background:#2da44e}
.r{background:#cf222e}.a{background:#d4a72c}.n{background:#afb8c1}form.inline{display:inline}
input,select,textarea{font:inherit;padding:3px}.banner{background:#fff8c5;padding:8px;border-radius:6px}
mark{background:#fff3b0}pre{white-space:pre-wrap;background:#f6f8fa;padding:12px;border-radius:6px}"""
DOT = {"pass": "g", "cured": "g", "fail": "r", "needs_review": "a", "not_applicable": "n"}


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{_e(title)}</title>"
                        f"<style>{CSS}</style></head><body><p class='banner'>Dummy data only: Harrow Creek Bank "
                        f"(fictional). Not a real record.</p><p><a href='/'>Loans</a> · <a href='/dashboard'>Dashboard"
                        f"</a></p>{body}</body></html>")


def review_state(engine, review_id: str) -> str:
    kinds = [d["kind"] for d in engine.store.q(
        "SELECT kind FROM decision WHERE review_id = ? AND result_id IS NULL ORDER BY created_at, rowid", review_id)]
    for k in reversed(kinds):
        if k in ("l2_agree", "l2_return", "l1_agree", "l1_override"):
            return {"l2_agree": "final (L2 checked)", "l2_return": "returned to L1", "l1_agree": "L1 signed",
                    "l1_override": "L1 overridden"}[k]
    return "draft" if latest_memo(engine, review_id) else "engine done"


def create_app(engine, uploads_dir: str = "logs/uploads") -> Starlette:
    def latest_cycle():
        rows = engine.store.q("""SELECT c.* FROM cycle c WHERE EXISTS (SELECT 1 FROM review r WHERE r.cycle_id = c.cycle_id)
                                 ORDER BY c.created_at DESC LIMIT 1""")
        return rows[0] if rows else None

    async def index(request: Request):
        cyc = latest_cycle()
        if not cyc:
            return _page("Loans", "<p>No review cycle yet. Run <code>python scripts/qc.py run</code>.</p>")
        eff = engine.store.effective_outcomes(cyc["cycle_id"])
        rows = []
        for rv in engine.store.reviews(cyc["cycle_id"]):
            res = engine.store.q("SELECT result_id FROM test_result WHERE review_id = ?", rv["review_id"])
            n = {k: sum(1 for r in res if eff[r["result_id"]] == k) for k in ("fail", "needs_review", "pass")}
            memo = latest_memo(engine, rv["review_id"])
            rows.append(f"<tr><td>{_e(rv['sample_id'])}</td><td><a href='/review/{_e(rv['review_id'])}'>"
                        f"{_e(rv['loan_id'])}</a></td><td>{_e(rv['segment'])}</td><td>{_e(rv['sample_reason'])}</td>"
                        f"<td><span class='dot r'></span>{n['fail']} <span class='dot a'></span>{n['needs_review']} "
                        f"<span class='dot g'></span>{n['pass']}</td><td>{_e(memo['suggested_rating_name'] if memo else '')}"
                        f"</td><td>{_e(review_state(engine, rv['review_id']))}</td></tr>")
        return _page("Loans", f"<h1>Review cycle {_e(cyc['review_date'])} · {_e(cyc['audit_type'])}</h1>"
                     f"<p>Pack {_e(cyc['pack_name'])} {_e(cyc['pack_version'])}, fingerprint "
                     f"{_e(cyc['pack_fingerprint'])}, policy {_e(cyc['policy_version'])}</p><table><tr><th>Sample</th>"
                     f"<th>Loan</th><th>Segment</th><th>Why sampled</th><th>Red · amber · green</th>"
                     f"<th>Suggested rating</th><th>Status</th></tr>{''.join(rows)}</table>")

    async def review(request: Request):
        rid = request.path_params["review_id"]
        rv = engine.store.q("SELECT * FROM review WHERE review_id = ?", rid)
        if not rv:
            return PlainTextResponse("not found", status_code=404)
        rv = rv[0]
        eff = engine.store.effective_outcomes(rv["cycle_id"])
        results = engine.store.q("SELECT * FROM test_result WHERE review_id = ? ORDER BY test_id", rid)
        tests = {t.id: t for _, t in engine.pack.audit(engine.store.cycle(rv["cycle_id"])["audit_type"]).tests}
        order = sorted(results, key=lambda r: ({"fail": 0, "needs_review": 1}.get(eff[r["result_id"]], 2), r["test_id"]))
        rows = []
        for r in order:
            o = eff[r["result_id"]]
            cites = "".join(f"<div><a href='/page/{_e(rid)}/{_e(c['doc_id'])}/{c['page']}?q={_e(c['quote'])}'>"
                            f"{_e(c['doc_id'])} p.{c['page']}</a>: “{_e(c['quote'])}”</div>"
                            for c in engine.store.citations(r["result_id"]))
            form = (f"<form class='inline' method='post' action='/review/{_e(rid)}/decide'>"
                    f"<input type='hidden' name='result_id' value='{_e(r['result_id'])}'>"
                    f"<select name='kind'><option value='l1_agree'>agree</option><option value='l1_override'>override"
                    f"</option></select><select name='new_outcome'><option value=''>-</option><option>pass</option>"
                    f"<option>fail</option><option>not_applicable</option></select>"
                    f"<input name='actor' placeholder='your name' size='8' required>"
                    f"<input name='reason' placeholder='reason' size='14' required><button>Save</button></form>"
                    f" <a href='/respond/{_e(r['result_id'])}'>response page</a>") if o in ("fail", "needs_review") else ""
            q = tests.get(r["test_id"])
            rows.append(f"<tr><td><span class='dot {DOT[o]}'></span>{_e(r['test_id'])}</td><td>{_e(q.question if q else '')}"
                        f"</td><td class='{_e(o)}'>{_e(o)}</td><td>{_e(r['severity'])}</td><td>{_e(r['message'])}{cites}"
                        f"</td><td>{form}</td></tr>")
        memo = latest_memo(engine, rid)
        memo_html = "<p>No memo yet.</p>"
        if memo:
            secs = "".join(f"<h3>{_e(s['title'])}</h3>" + "".join(f"<p>{_e(t['text'])}</p>" for t in s["sentences"])
                           for s in memo["body"]["sections"])
            qs = "".join(f"<tr><td>{_e(q['question'])}</td><td>{_e(q['answer'])}</td></tr>"
                         for q in memo["body"]["collateral_questionnaire"])
            removed = "".join(f"<li>{_e(x['text'])} ({_e(x['reason'])})</li>" for x in memo["removed"])
            memo_html = (f"<p>Version {memo['version']} by {_e(memo['author'])} · suggested rating "
                         f"<b>{_e(memo['suggested_rating_name'])}</b></p>{secs}<h3>Collateral risk questionnaire</h3>"
                         f"<table>{qs}</table>" + (f"<p>Removed by the guardrail:</p><ul>{removed}</ul>" if removed else ""))
        decisions = "".join(f"<tr><td>{_e(d['created_at'][:19])}</td><td>{_e(d['kind'])}</td><td>{_e(d['actor'])}</td>"
                            f"<td>{_e(d['result_id'] or 'whole loan')}</td><td>{_e(d['reason'])}</td></tr>"
                            for d in engine.store.q("SELECT * FROM decision WHERE review_id = ? ORDER BY created_at", rid))
        rever = "".join(f"<tr><td>{_e(o['kind'])}</td><td>{_e(o['status'])}</td><td>{_e(o['result_json'])}</td>"
                        f"<td>{'yes' if o['discrepancy'] else ''}</td></tr>"
                        for o in engine.reverifications(rv["cycle_id"]) if o["review_id"] == rid)
        sign = (f"<form method='post' action='/review/{_e(rid)}/decide'><select name='kind'>"
                f"<option value='l1_agree'>L1 sign</option><option value='l2_agree'>L2 check and sign</option>"
                f"<option value='l2_return'>L2 return to L1</option></select><input name='actor' placeholder='your name' "
                f"required><input name='reason' placeholder='reason or note' size='30' required><button>Save</button></form>")
        return _page(rv["loan_id"], f"<h1>{_e(rv['loan_id'])} · {_e(rv['segment'])}</h1><p>{_e(rv['sample_id'])}: "
                     f"{_e(rv['sample_reason'])} · {_e(rv['review_scope'])} · status <b>{_e(review_state(engine, rid))}</b>"
                     f"</p><h2>Worksheet</h2><table><tr><th>Test</th><th>Question</th><th>Result</th><th>Severity</th>"
                     f"<th>Why and evidence</th><th>L1</th></tr>{''.join(rows)}</table><h2>Memo</h2>"
                     f"<form method='post' action='/review/{_e(rid)}/memo'><button>Draft memo from findings</button></form>"
                     f"{memo_html}<h2>Sign-off</h2>{sign}<h2>Reverification</h2><form method='post' "
                     f"action='/review/{_e(rid)}/reverify'><select name='kind'><option>voe</option><option>voa</option>"
                     f"<option>tax_transcript</option><option>appraisal_field_review</option></select><button>Order"
                     f"</button></form><table><tr><th>Kind</th><th>Status</th><th>Result</th><th>Discrepancy</th></tr>"
                     f"{rever}</table><h2>History</h2><table>{decisions}</table>")

    async def page(request: Request):
        rid, doc, pg = request.path_params["review_id"], request.path_params["doc_id"], int(request.path_params["page"])
        rv = engine.store.q("SELECT loan_id FROM review WHERE review_id = ?", rid)
        if not rv or engine.judgment_env is None:
            return PlainTextResponse("not found", status_code=404)
        pages = await engine.judgment_env.tools.get_pages(rv[0]["loan_id"], doc, [pg])
        text = _e(pages[0]["text"])
        q = request.query_params.get("q")
        if q and _e(q) in text:
            text = text.replace(_e(q), f"<mark>{_e(q)}</mark>")
        return _page(f"{doc} p.{pg}", f"<h1>{_e(rv[0]['loan_id'])} · {_e(doc)} page {pg}</h1><pre>{text}</pre>")

    async def decide(request: Request):
        rid = request.path_params["review_id"]
        f = await request.form()
        try:
            engine.decide(rid, f["kind"], f["actor"], f["reason"], f.get("result_id") or None,
                          f.get("new_outcome") or None)
        except (ValueError, KeyError) as e:
            return PlainTextResponse(f"Not saved: {e}", status_code=400)
        return RedirectResponse(f"/review/{rid}", status_code=303)

    async def memo(request: Request):
        rid = request.path_params["review_id"]
        engine.draft_memo(rid)
        return RedirectResponse(f"/review/{rid}", status_code=303)

    async def reverify(request: Request):
        rid = request.path_params["review_id"]
        f = await request.form()
        engine.order_reverification(rid, f["kind"])
        return RedirectResponse(f"/review/{rid}", status_code=303)

    async def respond(request: Request):
        res_id = request.path_params["result_id"]
        r = engine.store.q("SELECT * FROM test_result WHERE result_id = ?", res_id)
        if not r:
            return PlainTextResponse("not found", status_code=404)
        r = r[0]
        if request.method == "POST":
            f = await request.form()
            up = f.get("document")
            data = await up.read() if up and getattr(up, "filename", "") else None
            try:
                engine.respond(res_id, f["kind"], f["responder"], f["team"], f["text"], data,
                               getattr(up, "filename", None), uploads_dir)
            except (ValueError, KeyError) as e:
                return PlainTextResponse(f"Not saved: {e}", status_code=400)
            return RedirectResponse(f"/respond/{res_id}", status_code=303)
        rows = "".join(f"<tr><td>{_e(x['created_at'][:19])}</td><td>{_e(x['kind'])}</td><td>{_e(x['team'])}</td>"
                       f"<td>{_e(x['text'])}</td><td>{_e(x['document_sha256'][:12] if x['document_sha256'] else '')}</td></tr>"
                       for x in engine.store.q("SELECT * FROM response WHERE result_id = ?", res_id))
        accept = (f"<form method='post' action='/review/{_e(r['review_id'])}/decide'>"
                  f"<input type='hidden' name='result_id' value='{_e(res_id)}'><select name='kind'>"
                  f"<option value='cure_accepted'>accept cure</option><option value='cure_rejected'>reject cure</option>"
                  f"<option value='rebuttal_accepted'>accept rebuttal</option><option value='rebuttal_rejected'>reject "
                  f"rebuttal</option></select><input name='actor' placeholder='reviewer' required><input name='reason' "
                  f"placeholder='reason' required><button>Decide</button></form>")
        return _page("Response", f"<h1>{_e(r['loan_id'])} · {_e(r['test_id'])}</h1><p class='{_e(r['outcome'])}'>"
                     f"{_e(r['outcome'])}: {_e(r['message'])}</p><h2>Answer this defect</h2><form method='post' "
                     f"enctype='multipart/form-data'><select name='kind'><option>rebuttal</option><option>cure</option>"
                     f"</select><input name='responder' placeholder='your name' required><input name='team' "
                     f"placeholder='team, e.g. underwriting' required><br><textarea name='text' rows='3' cols='70' "
                     f"required></textarea><br><input type='file' name='document'><button>Send</button></form>"
                     f"<h2>Responses</h2><table>{rows}</table><h2>Reviewer decision</h2>{accept}")

    async def dashboard(request: Request):
        rep = engine.report(request.query_params.get("cycle"))
        d = rep.get("defects", {})
        top = "".join(f"<tr><td>{_e(t['test_id'])}</td><td>{t['failed_loans']}</td></tr>" for t in rep.get("top_defects", []))
        trend = "".join(f"<tr><td>{_e(m['month'])}</td><td>{m['loans_reviewed']}</td><td>{m['gross_defect_rate_pct']}%</td>"
                        f"<td>{m['net_defect_rate_pct']}%</td></tr>" for m in rep.get("monthly_trend", []))
        plans = "".join(f"<tr><td>{_e(p['targets'])}</td><td>{_e(p['root_cause'])}</td><td>{_e(p['owner'])}</td>"
                        f"<td>{_e(p['due_date'])}</td><td>{_e(p['baseline_rate_pct'])}% → {_e(p['target_rate_pct'])}%"
                        f"</td><td>{_e(p['current_rate_pct'])}%</td><td>{_e(p['status'])}</td></tr>"
                        for p in rep.get("action_plans", []))
        return _page("Dashboard", f"<h1>QC dashboard</h1><p>Loans reviewed {d.get('loans_reviewed')} · gross defect "
                     f"rate {d.get('gross_defect_rate_pct')}% · net after cures {d.get('net_defect_rate_pct')}% · target "
                     f"{d.get('target_net_pct')}% · needs review {d.get('needs_review')}</p><p>Results due "
                     f"{_e(rep.get('timeliness', {}).get('results_due'))} · reverification discrepancies "
                     f"{rep.get('reverification', {}).get('discrepancies')} · defects without a response "
                     f"{rep.get('responses', {}).get('defects_without_response')} · population scan fails "
                     f"{rep.get('population_scan_fails')}</p><h2>Top defects</h2><table><tr><th>Test</th><th>Loans"
                     f"</th></tr>{top}</table><h2>Monthly trend</h2><table><tr><th>Month</th><th>Loans</th><th>Gross"
                     f"</th><th>Net</th></tr>{trend}</table><h2>Corrective action plans</h2><table><tr><th>Targets</th>"
                     f"<th>Root cause</th><th>Owner</th><th>Due</th><th>Baseline → target</th><th>Now</th><th>Status"
                     f"</th></tr>{plans}</table><p><a href='/report.json'>JSON</a> · <a href='/report.csv'>CSV</a></p>")

    async def report_json(request: Request):
        from mqc.engine.reports import to_json
        return PlainTextResponse(to_json(engine.report()), media_type="application/json")

    async def report_csv(request: Request):
        from mqc.engine.reports import to_csv
        return PlainTextResponse(to_csv(engine.report()), media_type="text/csv")

    return Starlette(routes=[
        Route("/", index), Route("/review/{review_id}", review),
        Route("/page/{review_id}/{doc_id}/{page:int}", page),
        Route("/review/{review_id}/decide", decide, methods=["POST"]),
        Route("/review/{review_id}/memo", memo, methods=["POST"]),
        Route("/review/{review_id}/reverify", reverify, methods=["POST"]),
        Route("/respond/{result_id}", respond, methods=["GET", "POST"]),
        Route("/dashboard", dashboard), Route("/report.json", report_json), Route("/report.csv", report_csv),
    ])
