import json, os, re, socket, subprocess, time, tempfile, traceback
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".harness" / "state"
STATE.mkdir(parents=True, exist_ok=True)
KB = (ROOT / "data" / "knowledge_base.json").read_bytes()
PY = ROOT / ".venv" / "Scripts" / "python.exe"
results = []
SELECTED_CASES={x.strip() for x in os.environ.get("SMARTPC_AUDIT_CASES","").split(",") if x.strip()}
def record(name, fn):
    if SELECTED_CASES and name.split("_",1)[0] not in SELECTED_CASES:
        return
    try:
        detail = fn()
        results.append({"case":name,"status":"PASS","detail":detail})
    except Exception as exc:
        results.append({"case":name,"status":"FAIL","detail":traceback.format_exc()[-3000:]})
    print(json.dumps(results[-1],ensure_ascii=True),flush=True)

def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

def server(path, p, entrypoint="app.py"):
    env = dict(os.environ, SMARTPC_KB_PATH=str(path), PYTHONUTF8="1")
    if entrypoint!="app.py":
        env["PYTHONPATH"]=str(ROOT)+os.pathsep+env.get("PYTHONPATH","")
    log = open(STATE/"browser-audit-server.log","ab")
    proc = subprocess.Popen([str(PY),"-m","streamlit","run",str(entrypoint),"--server.headless","true","--server.address","127.0.0.1","--server.port",str(p)],cwd=ROOT,env=env,stdout=log,stderr=log)
    log.close()
    import urllib.request
    for _ in range(100):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{p}/_stcore/health",timeout=1) as r:
                if r.read().strip()==b"ok": return proc
        except OSError: time.sleep(.1)
        if proc.poll() is not None: raise RuntimeError("server exited")
    proc.terminate()
    raise RuntimeError("health timeout")

def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=10)

def budget(page): return page.get_by_role("textbox",name="Ngân sách tối đa (VND)")
def button(page): return page.get_by_role("button",name="Tư vấn cấu hình")
def heading(page): return page.get_by_text("Yêu cầu cấu hình suy diễn",exact=True)
def ready(page): button(page).wait_for(timeout=12000)
def settle(page): page.wait_for_timeout(500)
def submit(page):
    button(page).click()
    expect(heading(page)).to_be_visible(timeout=10000)
    settle(page)
def select(page,label,opt):
    page.get_by_role("combobox",name=label).click()
    page.get_by_role("option",name=opt,exact=True).click()
    settle(page)
def check_no_exception(page):
    assert not page.get_by_test_id("stException").count(), page.get_by_test_id("stException").all_inner_texts()
def no_result(page):
    expect(heading(page)).to_have_count(0,timeout=8000)
def set_budget(page,val):
    budget(page).fill(str(val))
    budget(page).press("Enter")
    settle(page)
def metric(page,label):
    vals=page.get_by_test_id("stMetric").all()
    for m in vals:
        if m.get_by_test_id("stMetricLabel").inner_text().strip()==label:
            return m.get_by_test_id("stMetricValue").inner_text().strip()
    raise AssertionError("missing metric "+label)
def money(x):
    assert re.fullmatch(r"(?:0|[1-9][0-9]{0,2}(?:\.[0-9]{3})*) VND",x),f"invalid displayed VND: {x!r}"
    return int(x.removesuffix(" VND").replace(".",""))
def vnd(value): return f"{value:,}".replace(",", ".") + " VND"
def caption(page, amount):
    expect(page.get_by_text(f"Kết quả lần tư vấn đã gửi — ngân sách {vnd(amount)}.", exact=True)).to_be_visible(timeout=10000)
    assert budget(page).input_value()==str(amount), "input budget differs from submitted budget"
def tables(page):
    return page.locator("table").evaluate_all("(ts)=>ts.filter(t=>t.getClientRects().length).map(t=>Array.from(t.rows,r=>Array.from(r.cells,c=>c.innerText)))")
def metric_values(page,label):
    return page.get_by_test_id("stMetric").evaluate_all("(ms,label)=>ms.filter(m=>m.getClientRects().length&&m.querySelector('[data-testid=stMetricLabel]')?.innerText.trim()===label).map(m=>m.querySelector('[data-testid=stMetricValue]').innerText.trim())",label)
def assert_consultation(page, amount, types, *, expected=None, reserve=0, no_cards=()):
    caption(page,amount)
    expect(heading(page)).to_be_visible()
    expect(page.get_by_text("Vết suy diễn luật đã kích hoạt (Rule Trace)",exact=True)).to_be_visible(timeout=10000)
    expect(page.get_by_test_id("stStatusWidget")).to_be_hidden(timeout=12000)
    assert set(metric(page,"Loại máy đề xuất").split(", "))==set(types),(metric(page,"Loại máy đề xuất"),types)
    assert page.get_by_text("Đề xuất Laptop",exact=True).count()==int("Laptop" in types),types
    assert page.get_by_text("Đề xuất PC để bàn",exact=True).count()==int("PC để bàn" in types),types
    actual={}
    remaining=[]
    for kind,label in (("Laptop","Tổng chi phí"),("PC để bàn","Tổng chi phí PC")):
        values=[money(x) for x in metric_values(page,label)]
        if kind in types and kind not in no_cards:
            assert 1<=len(values)<=3, f"{kind}: expected feasible cards, found {values}"
            assert values==sorted(values) and all(0<x<=amount for x in values),values
        else:
            assert not values, f"{kind}: unexpected cards {values}"
        if expected is not None and kind in expected:
            assert values==expected[kind],(kind,values,expected[kind])
        actual[kind]=values
    remaining=[money(x) for x in metric_values(page,"Ngân sách còn dư")]
    assert remaining==[amount-x for x in actual["Laptop"]+actual["PC để bàn"]],remaining
    parts=[money(x) for x in metric_values(page,"Giá linh kiện")]
    reserves=[money(x) for x in metric_values(page,"Dự phòng ngoại vi")]
    assert reserves==[reserve]*len(actual["PC để bàn"]),(reserves,reserve,actual)
    assert len(parts)==len(reserves) and [p+r for p,r in zip(parts,reserves)]==actual["PC để bàn"],(parts,reserves,actual)
    comparisons=[t for t in tables(page) if t and "Hạng" in t[0] and "Tổng chi phí" in t[0]]
    expected_tables=[v for v in actual.values() if len(v)>1]
    assert len(comparisons)==len(expected_tables),(len(comparisons),expected_tables)
    laptop_titles=page.get_by_role("heading",name=re.compile(r"^#\d+ — ")).all_inner_texts()
    laptop_ids=[m.group() for title in laptop_titles if (m:=re.search(r"DEMO-L\d+",title))]
    desktop_ids=[t.split(" | Nguồn dữ liệu:",1)[0].removeprefix("Mã cấu hình: ").strip() for t in page.get_by_text(re.compile(r"^Mã cấu hình: ")).all_inner_texts()]
    assert len(laptop_ids)==len(actual["Laptop"]) and len(desktop_ids)==len(actual["PC để bàn"]),(laptop_ids,desktop_ids,actual)
    assert len(set(laptop_ids+desktop_ids))==len(laptop_ids+desktop_ids)
    expected_ids=[ids for ids in (laptop_ids,desktop_ids) if len(ids)>1]
    for table,values,card_ids in zip(comparisons,expected_tables,expected_ids):
        cols=table[0];rows=table[1:]
        assert len(rows)==len(values)
        assert [r[cols.index("Hạng")] for r in rows]==[f"#{i+1}" for i in range(len(values))]
        ids=[r[cols.index("Mã")] for r in rows]
        assert len(set(ids))==len(ids) and all(not x.startswith("REF-") for x in ids)
        assert ids==card_ids,(ids,card_ids)
        assert [money(r[cols.index("Tổng chi phí")]) for r in rows]==values
        assert [money(r[cols.index("Còn dư")]) for r in rows]==[amount-v for v in values]
    component_tables=[t for t in tables(page) if t and "Loại" in t[0] and "Giá" in t[0]]
    assert len(component_tables)==len(parts)
    for table,part_total in zip(component_tables,parts):
        column=table[0].index("Giá")
        assert sum(money(r[column]) for r in table[1:] if r[column].endswith(" VND"))==part_total
    assert page.get_by_text("Giải thích đề xuất:",exact=True).count()==len(laptop_ids)+len(desktop_ids)
    reason_lines=page.locator(".st-key-consultation_results li").all_inner_texts()
    costs=[line for line in reason_lines if line.startswith(("Chi phí:","Chi phí linh kiện "))]
    assert len(costs)==len(remaining),(costs,remaining)
    for line,total,left in zip(costs,actual["Laptop"]+actual["PC để bàn"],remaining):
        assert vnd(total) in line and f"còn dư {vnd(left)}" in line,line
    if no_cards:
        assert page.get_by_test_id("stAlert").filter(has_text="BUD06").count()>=len(no_cards)
    check_no_exception(page)
    return actual
def layout_check(page):
    layout=page.evaluate("""()=>{
      const values=[...document.querySelectorAll('[data-testid=stMetricValue]')].filter(e=>e.getClientRects().length);
      const clipped=[];
      for(const root of values){
        const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
        while(walker.nextNode()){
          const node=walker.currentNode;
          if(!node.textContent.trim())continue;
          const range=document.createRange();range.selectNodeContents(node);
          const rects=[...range.getClientRects()];
          for(let e=node.parentElement;e&&root.contains(e);e=e.parentElement){
            const css=getComputedStyle(e),box=e.getBoundingClientRect();
            if(!['hidden','clip','auto','scroll'].includes(css.overflowX))continue;
            if(rects.some(r=>r.left<box.left-2||r.right>box.right+2)||e.scrollWidth>e.clientWidth+2){
              clipped.push({text:root.innerText,width:e.clientWidth,scroll:e.scrollWidth,title:root.getAttribute('title')||e.getAttribute('title')||null});
              break;
            }
          }
        }
      }
      return {width:innerWidth,body:document.body.scrollWidth,metrics:values.length,clipped};
    }""")
    assert layout["metrics"]>0,layout
    assert layout["body"]<=layout["width"]+2,layout
    assert not layout["clipped"],layout
    return layout
def open_page(ctx,url):
    p=ctx.new_page();p.goto(url);ready(p);return p

with tempfile.TemporaryDirectory(prefix="pw-audit-",dir=STATE) as tmp, sync_playwright() as pw:
    fixture=Path(tmp)/"copy.json";fixture.write_bytes(KB)
    pnum=port();url=f"http://127.0.0.1:{pnum}"
    proc=server(fixture,pnum)
    browser=pw.chromium.launch(channel="chrome",headless=True)
    try:
        ctx=browser.new_context(viewport={"width":1280,"height":800})
        page=open_page(ctx,url)
        def draft():
            submit(page)
            assert_consultation(page,15000000,("Laptop","PC để bàn"))
            budget(page).fill("123456")
            settle(page)
            visible=heading(page).is_visible()
            screenshot=STATE/"browser-audit-draft.png"
            page.screenshot(path=str(screenshot))
            assert not visible, "visible old recommendations while focused draft displays 123456 (no Enter/blur)"
            return "old recommendations not visible during draft"
        record("E01_focused_uncommitted_draft",draft)
        page.reload();ready(page)
        def rapid():
            budget(page).fill("28000000")
            select(page,"Loại máy mong muốn","Laptop (laptop)")
            select(page,"Mức độ di chuyển","Cao — thường xuyên mang theo (high)")
            button(page).dblclick()
            expect(heading(page)).to_be_visible(timeout=10000)
            return assert_consultation(page,28000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
        record("E02_multi_field_double_submit",rapid)
        def refresh():
            page.reload();ready(page);no_result(page)
            assert budget(page).input_value()=="15000000"
            submit(page)
            assert_consultation(page,15000000,("Laptop","PC để bàn"))
            return "fresh session starts without prior results"
        record("E03_refresh",refresh)
        def simultaneous():
            other=browser.new_context()
            try:
                p2=open_page(other,url)
                set_budget(page,20000000)
                set_budget(p2,6000000)
                select(page,"Loại máy mong muốn","Laptop (laptop)")
                select(p2,"Loại máy mong muốn","PC để bàn (desktop)")
                button(page).click();button(p2).click()
                expect(heading(page)).to_be_visible();expect(heading(p2)).to_be_visible()
                a=assert_consultation(page,20000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
                b=assert_consultation(p2,6000000,("PC để bàn",),expected={"PC để bàn":[4650000,4850000,4900000]})
                return {"session_a":a,"session_b":b}
            finally: other.close()
        record("E04_concurrent_isolated_sessions",simultaneous)
        def accounting():
            page.reload();ready(page)
            set_budget(page,26000000)
            select(page,"Loại máy mong muốn","PC để bàn (desktop)")
            page.get_by_test_id("stCheckbox").filter(has_text="Đã có sẵn ngoại vi").locator("label").click()
            r=page.get_by_role("textbox",name=re.compile("Ngân sách dự phòng"))
            r.fill("3500000");r.press("Enter");settle(page)
            submit(page)
            tables=page.locator("table").evaluate_all("(ts)=>ts.map(t=>Array.from(t.rows,r=>Array.from(r.cells,c=>c.innerText)))")
            comp=next(t for t in tables if "Hạng" in t[0] and "Tổng chi phí" in t[0])
            c=comp[0]
            parts=[t for t in tables if "Loại" in t[0] and "Giá" in t[0]]
            assert 1<=len(parts)==len(comp)-1<=3
            totals=[]
            for row,pt in zip(comp[1:],parts):
                priceidx=pt[0].index("Giá")
                component_sum=sum(money(x[priceidx]) for x in pt[1:] if "VND" in x[priceidx])
                total=money(row[c.index("Tổng chi phí")]); rem=money(row[c.index("Còn dư")])
                assert component_sum+3500000==total and rem==26000000-total
                totals.append(total)
            assert totals==sorted(totals)
            assert_consultation(page,26000000,("PC để bàn",),expected={"PC để bàn":[8150000,8350000,8400000]},reserve=3500000)
            page.get_by_text("Vết suy diễn luật đã kích hoạt (Rule Trace)",exact=True).click()
            expect(page.get_by_text("TYPE05",exact=True).first).to_be_visible()
            body=page.locator("body").inner_text()
            assert "3.500.000 VND" in body and "TYPE01" in body and "SPEC01" in body
            check_no_exception(page)
            return {"totals":totals,"component_tables":len(parts),"trace":["TYPE01","TYPE05","SPEC01"]}
        record("E05_independent_component_accounting_and_trace",accounting)
        def boundary():
            page.reload();ready(page);select(page,"Loại máy mong muốn","Laptop (laptop)")
            set_budget(page,7499999);submit(page)
            assert_consultation(page,7499999,("Laptop",),no_cards=("Laptop",))
            assert page.get_by_test_id("stAlert").filter(has_text="BUD06").count()==1
            set_budget(page,7500000);submit(page)
            assert_consultation(page,7500000,("Laptop",),expected={"Laptop":[7500000]})
            assert metric(page,"Tổng chi phí")=="7.500.000 VND"
            assert metric(page,"Ngân sách còn dư")=="0 VND"
            assert "DEMO-L01" in page.locator("body").inner_text()
            return "office laptop fixture price boundary 7,499,999/7,500,000"
        record("E06_exact_budget_one_vnd_boundary",boundary)
        def keyboard():
            page.reload();ready(page)
            budget(page).focus();page.keyboard.press("Control+a");page.keyboard.type("18000000");page.keyboard.press("Enter");settle(page)
            button(page).focus();page.keyboard.press("Enter")
            expect(heading(page)).to_be_visible()
            assert_consultation(page,18000000,("Laptop","PC để bàn"))
            for _ in range(10): page.keyboard.press("Tab")
            active=page.evaluate("()=>({tag:document.activeElement.tagName,label:document.activeElement.getAttribute('aria-label')})")
            check_no_exception(page)
            return active
        record("E07_keyboard_activation_and_tab",keyboard)
        def touch():
            mobile=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,device_scale_factor=2)
            try:
                mp=open_page(mobile,url)
                button(mp).tap();expect(heading(mp)).to_be_visible();settle(mp)
                assert_consultation(mp,15000000,("Laptop","PC để bàn"))
                layout=layout_check(mp)
                mp.screenshot(path=str(STATE/"browser-audit-touch.png"),full_page=False)
                assert layout["body"]<=layout["width"]+2,layout
                return layout
            finally: mobile.close()
        record("E08_touch_and_metric_clipping",touch)
        def restart():
            global proc
            sockets=[];page.on("websocket",lambda ws:sockets.append(ws))
            page.reload();ready(page);submit(page)
            assert_consultation(page,15000000,("Laptop","PC để bàn"))
            assert sockets and not sockets[-1].is_closed()
            old_socket=sockets[-1]
            stop(proc)
            deadline=time.monotonic()+8
            while time.monotonic()<deadline and not old_socket.is_closed(): page.wait_for_timeout(150)
            assert old_socket.is_closed(),"WebSocket close not observed"
            proc=server(fixture,pnum)
            def reconnected():
                return any(w is not old_socket and not w.is_closed() for w in sockets)
            deadline=time.monotonic()+12
            while time.monotonic()<deadline and not reconnected():
                page.wait_for_timeout(150)
            automatic=reconnected()
            if not automatic:
                page.reload();ready(page)
                assert reconnected(),"manual refresh did not establish a new socket"
            mode="automatic reconnect" if automatic else "manual refresh recovery"
            ready(page)
            set_budget(page,19000000);submit(page)
            fresh=assert_consultation(page,19000000,("Laptop","PC để bàn"),expected={"Laptop":[7500000,8500000,10500000],"PC để bàn":[4650000,4850000,4900000]})
            return {"websocket_closed":True,"recovery":mode,"budget":19000000,"fresh":fresh}
        record("E09_server_restart_websocket_recovery",restart)
        def kb_case(name, mutate):
            def run():
                if fixture.exists(): fixture.unlink()
                mutate()
                page.reload()
                expect(page.get_by_text("Lỗi nạp hoặc xác thực cơ sở tri thức JSON. Không thể đưa ra đề xuất an toàn.",exact=True)).to_be_visible(timeout=6000)
                assert button(page).count()==0
                check_no_exception(page)
                fixture.write_bytes(KB)
                page.reload();ready(page);submit(page)
                assert_consultation(page,15000000,("Laptop","PC để bàn"))
                return "controlled error + recovery after restore"
            try: record(name,run)
            finally:
                fixture.write_bytes(KB)
        kb_case("E10_missing_file",lambda:None)
        kb_case("E11_truncated_json",lambda:fixture.write_bytes(KB[:len(KB)//2]))
        kb_case("E12_invalid_utf8",lambda:fixture.write_bytes(b"\xff\xfe\xfa"))
        kb_case("E13_deep_json",lambda:fixture.write_bytes(b"["*1500+b"0"+b"]"*1500))
        kb_case("E14_oversized_json_integer",lambda:fixture.write_bytes(b'{"bad":'+b"9"*4400+b"}"))
        def directory_case():
            fixture.unlink();fixture.mkdir()
            try:
                page.reload()
                expect(page.get_by_text("Lỗi nạp hoặc xác thực cơ sở tri thức JSON. Không thể đưa ra đề xuất an toàn.",exact=True)).to_be_visible(timeout=6000)
                assert button(page).count()==0
                check_no_exception(page)
            finally: fixture.rmdir();fixture.write_bytes(KB)
            page.reload();ready(page)
            submit(page)
            assert_consultation(page,15000000,("Laptop","PC để bàn"))
            return "directory in place of file handled, recovered"
        record("E15_unreadable_directory_path",directory_case)
        def changed_kb():
            page.reload();ready(page)
            select(page,"Loại máy mong muốn","Laptop (laptop)")
            submit(page)
            assert_consultation(page,15000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
            assert metric(page,"Tổng chi phí")=="7.500.000 VND"
            changed=json.loads(KB)
            changed["demo_catalog"]["laptops"][0]["price_vnd"]=8000000
            fixture.write_text(json.dumps(changed),encoding="utf-8")
            try:
                page.get_by_test_id("stMainMenu").click()
                page.get_by_text("Rerun",exact=True).click(timeout=3000)
                expect(page.get_by_text("Cơ sở tri thức đã thay đổi.",exact=False)).to_be_visible(timeout=8000)
                no_result(page)
                submit(page)
                assert_consultation(page,15000000,("Laptop",),expected={"Laptop":[8000000,8500000,10500000]})
                assert metric(page,"Tổng chi phí")=="8.000.000 VND"
                return "same session invalidated old 7.5m result, resubmit shows 8m"
            finally:
                fixture.write_bytes(KB)
        record("E16_changed_knowledge_same_session",changed_kb)
        def direct_draft_submit():
            page.reload();ready(page);submit(page)
            budget(page).fill("7500000")
            button(page).click()
            expect(heading(page)).to_be_visible(timeout=10000)
            settle(page)
            assert "7.500.000 VND" in page.locator("body").inner_text()
            assert "Kết quả lần tư vấn đã gửi — ngân sách 7.500.000 VND." in page.locator("body").inner_text()
            assert_consultation(page,7500000,("Laptop","PC để bàn"),expected={"Laptop":[7500000]})
            check_no_exception(page)
            return "direct submit commits focused monetary draft and uses new budget"
        record("E17_direct_submit_focused_draft",direct_draft_submit)
        def keyboard_tab_only():
            page.reload();ready(page)
            visited=[]
            for _ in range(50):
                page.keyboard.press("Tab")
                current=page.evaluate("()=>({tag:document.activeElement.tagName,text:document.activeElement.innerText,aria:document.activeElement.getAttribute('aria-label')})")
                visited.append(current)
                if current["tag"]=="BUTTON" and current["text"].strip()=="Tư vấn cấu hình":
                    page.keyboard.press("Enter")
                    expect(heading(page)).to_be_visible(timeout=10000)
                    assert_consultation(page,15000000,("Laptop","PC để bàn"))
                    return {"tab_steps":len(visited),"keyboard_submit":True}
            raise AssertionError("submit not reached in 50 Tab steps")
        record("E18_tab_only_submit",keyboard_tab_only)
        def negative_controls():
            isolated=browser.new_context()
            detected=[]
            try:
                target=open_page(isolated,url)
                select(target,"Loại máy mong muốn","Laptop (laptop)")
                set_budget(target,19000000)
                submit(target)
                oracle=lambda:assert_consultation(target,19000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
                oracle()
                layout_check(target)
                mutations=[
                    ("missing_cards","()=>{for(const e of document.querySelectorAll('[data-testid=stMetric]'))if(e.querySelector('[data-testid=stMetricLabel]')?.innerText.trim()==='Tổng chi phí')e.remove()}",oracle),
                    ("stale_caption","()=>{const e=[...document.querySelectorAll('p')].find(e=>e.innerText==='Kết quả lần tư vấn đã gửi — ngân sách 19.000.000 VND.');if(!e)throw Error('caption missing');e.innerText='Kết quả lần tư vấn đã gửi — ngân sách 15.000.000 VND.'}",oracle),
                    ("wrong_remaining","()=>{const e=[...document.querySelectorAll('[data-testid=stMetric]')].find(e=>e.querySelector('[data-testid=stMetricLabel]')?.innerText.trim()==='Ngân sách còn dư');e.querySelector('[data-testid=stMetricValue]').innerText='1 VND'}",oracle),
                    ("wrong_comparison","()=>{const t=[...document.querySelectorAll('table')].find(t=>t.rows[0].innerText.includes('Tổng chi phí'));t.rows[1].cells[[...t.rows[0].cells].findIndex(c=>c.innerText==='Tổng chi phí')].innerText='1 VND'}",oracle),
                    ("clipped_metric","()=>{const root=document.querySelector('[data-testid=stMetricValue]');const e=root.firstElementChild||root;e.style.setProperty('display','block','important');e.style.setProperty('width','12px','important');e.style.setProperty('max-width','12px','important');e.style.setProperty('white-space','nowrap','important');e.style.setProperty('overflow','hidden','important')}",lambda:layout_check(target)),
                ]
                for name,mutate,verify in mutations:
                    target.reload();ready(target)
                    select(target,"Loại máy mong muốn","Laptop (laptop)")
                    set_budget(target,19000000);submit(target);oracle()
                    target.evaluate(mutate)
                    try:
                        verify()
                    except AssertionError:
                        detected.append(name)
                    else:
                        raise AssertionError("false PASS: "+name)
                assert len(detected)==len(mutations)
                return {"detected":detected,"isolation":"separate browser context, mutated rendered DOM only"}
            finally: isolated.close()
        record("M01_negative_controls",negative_controls)
        def source_mutants():
            source=(ROOT/"app.py").read_text(encoding="utf-8")
            controls=[
                ("missing_cards","_render_laptop_card(rec)","pass"),
                ("stale_caption","format_vnd(last_result.input_facts['budget_vnd'])","format_vnd(15000000)"),
                ("clipping_css","{white-space:normal !important;overflow-wrap:anywhere;min-width:0;text-overflow:clip}","{white-space:nowrap !important;overflow:hidden !important;width:20px !important;text-overflow:ellipsis}"),
            ]
            detected=[]
            for name,old,new in controls:
                assert source.count(old)==1,name
                path=Path(tmp)/f"mutant_{name}.py"
                path.write_text(source.replace(old,new),encoding="utf-8")
                mpnum=port()
                mutant_proc=server(fixture,mpnum,path)
                isolated=browser.new_context(viewport={"width":1280,"height":800})
                try:
                    target=open_page(isolated,f"http://127.0.0.1:{mpnum}")
                    select(target,"Loại máy mong muốn","Laptop (laptop)")
                    set_budget(target,19000000);submit(target)
                    check_no_exception(target)
                    if name=="missing_cards":
                        caption(target,19000000)
                        assert not metric_values(target,"Tổng chi phí")
                    elif name=="stale_caption":
                        expect(target.get_by_text("Kết quả lần tư vấn đã gửi — ngân sách 15.000.000 VND.",exact=True)).to_be_visible()
                        assert budget(target).input_value()=="19000000"
                    else:
                        assert_consultation(target,19000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
                    try:
                        if name=="clipping_css":
                            layout_check(target)
                        else:
                            assert_consultation(target,19000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
                    except AssertionError as exc:
                        detected.append({"mutation":name,"failure":str(exc)[:150]})
                    else:
                        raise AssertionError("source mutant survived: "+name)
                finally:
                    isolated.close();stop(mutant_proc)
            assert len(detected)==len(controls)
            assert (ROOT/"app.py").read_text(encoding="utf-8")==source
            return detected
        record("M02_isolated_source_mutants",source_mutants)
        def trace_ids(target):
            exp=target.get_by_text("Vết suy diễn luật đã kích hoạt (Rule Trace)",exact=True)
            if not target.locator("table").filter(has_text="Sự kiện khớp").first.is_visible():
                exp.click()
            trace=next(t for t in tables(target) if "Sự kiện khớp" in t[0] and "Mã luật" in t[0])
            ids=[r[trace[0].index("Mã luật")] for r in trace[1:]]
            assert ids
            reason_lines=[line for line in target.locator(".st-key-consultation_results li").all_inner_texts() if line.startswith("Luật suy diễn đã kích hoạt: ")]
            assert len(reason_lines)==target.get_by_text("Giải thích đề xuất:",exact=True).count()>0
            for line in reason_lines:
                assert set(re.findall(r"\b(?:TYPE|SPEC)\d{2}\b",line))==set(ids),line
            return set(ids)
        def purpose(target,name):
            target.get_by_test_id("stMultiSelect").locator("input").click()
            target.get_by_role("option",name=name,exact=True).click()
            target.keyboard.press("Escape")
            settle(target)
        def opposing_and_switching():
            page.reload();ready(page)
            set_budget(page,26000000)
            purpose(page,"Lập trình (programming)")
            purpose(page,"Dựng phim 4K / 3D (video_3d)")
            select(page,"Loại máy mong muốn","Laptop (laptop)")
            other=browser.new_context()
            try:
                low=open_page(other,url)
                set_budget(low,5000000);select(low,"Loại máy mong muốn","PC để bàn (desktop)")
                third=open_page(other,url)
                set_budget(third,1000000);select(third,"Mức độ di chuyển","Cao — thường xuyên mang theo (high)")
                button(page).click();button(low).click();button(third).click()
                high=assert_consultation(page,26000000,("Laptop",),expected={"Laptop":[22900000,24900000]})
                low_result=assert_consultation(low,5000000,("PC để bàn",),expected={"PC để bàn":[4650000,4850000,4900000]})
                empty=assert_consultation(third,1000000,("Laptop",),no_cards=("Laptop",))
                assert metric(page,"RAM / SSD tối thiểu")=="32 GB / 1000 GB"
                assert metric(page,"CPU / GPU tối thiểu")=="Tier 3 / Tier 3"
                assert "8 GB" in metric(page,"GPU rời")
                actual_trace=trace_ids(page)
                assert actual_trace=={"TYPE01","SPEC01","SPEC02","SPEC07","SPEC08"},actual_trace
                actual_trace=trace_ids(low)
                assert actual_trace=={"TYPE01","SPEC01"},actual_trace
                select(page,"Loại máy mong muốn","PC để bàn (desktop)");no_result(page);submit(page)
                desktop=assert_consultation(page,26000000,("PC để bàn",))
                assert metric(page,"RAM / SSD tối thiểu")=="32 GB / 1000 GB"
                actual_trace=trace_ids(page)
                assert actual_trace=={"TYPE01","SPEC01","SPEC02","SPEC07","SPEC08"},actual_trace
                select(page,"Loại máy mong muốn","Tự động suy diễn (auto)");no_result(page);submit(page)
                both=assert_consultation(page,26000000,("Laptop","PC để bàn"),expected={"Laptop":[22900000,24900000],"PC để bàn":desktop["PC để bàn"]})
                actual_trace=trace_ids(page)
                assert actual_trace=={"TYPE04","SPEC01","SPEC02","SPEC07","SPEC08"},actual_trace
                assert_consultation(low,5000000,("PC để bàn",),expected={"PC để bàn":low_result["PC để bàn"]})
                assert_consultation(third,1000000,("Laptop",),no_cards=("Laptop",))
                return {"high":high,"low":low_result,"third":empty,"auto":both}
            finally: other.close()
        record("E19_opposing_sessions_multi_purpose_switch_trace",opposing_and_switching)
        def reserve_boundary():
            page.reload();ready(page);set_budget(page,12000000)
            page.get_by_test_id("stCheckbox").filter(has_text="Đã có sẵn ngoại vi").locator("label").click()
            r=page.get_by_role("textbox",name=re.compile("Ngân sách dự phòng"))
            out=[]
            for amount,prices in ((7350000,[12000000]),(7350001,[]),(12000000,[])):
                r.fill(str(amount));r.press("Enter");settle(page);submit(page)
                out.append(assert_consultation(page,12000000,("Laptop","PC để bàn"),expected={"Laptop":[7500000,8500000,10500000],"PC để bàn":prices},reserve=amount,no_cards=() if prices else ("PC để bàn",)))
            return out
        record("E20_reserve_one_vnd_and_full_budget",reserve_boundary)
        def tie_maintenance():
            page.reload();ready(page)
            select(page,"Loại máy mong muốn","Laptop (laptop)")
            set_budget(page,15000000);submit(page)
            assert_consultation(page,15000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
            data=json.loads(KB)
            for l in data["demo_catalog"]["laptops"]:
                if l["id"] in {"DEMO-L01","DEMO-L02","DEMO-L03","DEMO-L04","DEMO-L05"}:
                    l["price_vnd"]=7500000
            data["demo_catalog"]["laptops"].reverse()
            fixture.write_text(json.dumps(data),encoding="utf-8")
            try:
                page.get_by_test_id("stMainMenu").click();page.get_by_text("Rerun",exact=True).click()
                expect(page.get_by_text("Cơ sở tri thức đã thay đổi.",exact=False)).to_be_visible(timeout=8000)
                no_result(page);submit(page)
                assert_consultation(page,15000000,("Laptop",),expected={"Laptop":[7500000]*3})
                table=next(t for t in tables(page) if "Hạng" in t[0])
                ids=[r[table[0].index("Mã")] for r in table[1:]]
                assert ids==["DEMO-L04","DEMO-L05","DEMO-L03"],ids
                scores=[int(r[table[0].index("Điểm vượt ngưỡng")]) for r in table[1:]]
                assert scores==[4,4,3],scores
                return {"order":ids,"scores":scores,"reason":"BR14 same price, equal fit resolved by ID; fixture order reversed"}
            finally: fixture.write_bytes(KB)
        record("E21_valid_kb_tie_and_live_invalidation",tie_maintenance)
        def history():
            page.reload();ready(page);set_budget(page,17000000);submit(page)
            assert_consultation(page,17000000,("Laptop","PC để bàn"))
            page.goto("about:blank")
            page.go_back();ready(page)
            restored="fresh session"
            if heading(page).is_visible():
                assert_consultation(page,int(budget(page).input_value()),("Laptop","PC để bàn"))
                restored="consistent retained result"
            else:
                assert not metric_values(page,"Tổng chi phí") and not metric_values(page,"Tổng chi phí PC")
            page.go_forward()
            assert page.url=="about:blank"
            page.go_back();ready(page)
            set_budget(page,21000000);submit(page)
            return {"back":restored,"new":assert_consultation(page,21000000,("Laptop","PC để bàn"))}
        record("E22_back_forward",history)
        def resize():
            page.reload();ready(page);set_budget(page,26000000)
            purpose(page,"Dựng phim 4K / 3D (video_3d)");submit(page)
            expected=assert_consultation(page,26000000,("Laptop","PC để bàn"))
            out=[]
            try:
                for width in (1000,768,640,390,320,1280):
                    page.set_viewport_size({"width":width,"height":800});settle(page)
                    assert_consultation(page,26000000,("Laptop","PC để bàn"),expected=expected)
                    out.append(layout_check(page))
                return out
            finally: page.set_viewport_size({"width":1280,"height":800})
        record("E23_resize_with_results",resize)
        def zoom():
            with tempfile.TemporaryDirectory(prefix="chrome-zoom-",dir=STATE) as profile:
                zoom_ctx=pw.chromium.launch_persistent_context(profile,channel="chrome",headless=True,viewport={"width":1280,"height":800})
                try:
                    zp=zoom_ctx.pages[0];zp.goto(url);ready(zp)
                    set_budget(zp,26000000);purpose(zp,"Dựng phim 4K / 3D (video_3d)");submit(zp)
                    expected=assert_consultation(zp,26000000,("Laptop","PC để bàn"))
                    before=zp.evaluate("()=>({w:innerWidth,dpr:devicePixelRatio})")
                    settings=zoom_ctx.new_page();settings.goto("chrome://settings/appearance")
                    settings.locator("#zoomLevel").select_option("2")
                    expect(settings.locator("#zoomLevel")).to_have_value("2")
                    settings.close();zp.bring_to_front();settle(zp)
                    after=zp.evaluate("()=>({w:innerWidth,dpr:devicePixelRatio})")
                    assert abs(after["dpr"]/before["dpr"]-2)<0.05,(before,after)
                    assert_consultation(zp,26000000,("Laptop","PC để bàn"),expected=expected)
                    layout=layout_check(zp)
                    zp.screenshot(path=str(STATE/"browser-audit-zoom200.png"))
                    return {"before":before,"after":after,"layout":layout}
                finally: zoom_ctx.close()
        record("E24_native_chrome_zoom_200",zoom)
        def interrupted_submit():
            isolated=browser.new_context()
            state={"armed":False,"dropped":0,"connections":0}
            def route(ws):
                state["connections"]+=1
                remote=ws.connect_to_server()
                def message(payload):
                    if state["armed"] and isinstance(payload,bytes) and b"FormSubmitter:consultation_submit" in payload:
                        state["armed"]=False;state["dropped"]+=1
                        remote.close();ws.close()
                    else:remote.send(payload)
                ws.on_message(message)
            isolated.route_web_socket(re.compile(r"/_stcore/stream"),route)
            try:
                target=open_page(isolated,url);set_budget(target,16000000);submit(target)
                assert_consultation(target,16000000,("Laptop","PC để bàn"))
                set_budget(target,22000000);no_result(target)
                state["armed"]=True
                button(target).click()
                deadline=time.monotonic()+15
                while time.monotonic()<deadline and (state["dropped"]!=1 or state["connections"]<2):
                    target.wait_for_timeout(200)
                assert state["dropped"]==1 and state["connections"]>=2,state
                ready(target)
                if heading(target).is_visible():
                    assert_consultation(target,22000000,("Laptop","PC để bàn"))
                    mode="automatic result"
                else:
                    set_budget(target,22000000);submit(target)
                    mode="automatic socket reconnect, explicit resend"
                fresh=assert_consultation(target,22000000,("Laptop","PC để bàn"))
                return {**state,"recovery":mode,"fresh":fresh}
            finally: isolated.close()
        record("E25_interrupted_submit_websocket",interrupted_submit)
        def keyboard_choices_and_trace():
            page.reload();ready(page)
            choice=page.get_by_role("combobox",name="Loại máy mong muốn")
            choice.focus()
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Home")
            page.keyboard.press("Enter")
            settle(page)
            expect(page.get_by_test_id("stSelectbox").filter(has_text="Loại máy mong muốn")).to_contain_text("Laptop (laptop)")
            button(page).focus();page.keyboard.press("Enter")
            assert_consultation(page,15000000,("Laptop",),expected={"Laptop":[7500000,8500000,10500000]})
            exp=page.get_by_text("Vết suy diễn luật đã kích hoạt (Rule Trace)",exact=True).locator("xpath=ancestor::summary")
            exp.focus();page.keyboard.press("Enter")
            expect(page.locator("table").filter(has_text="Sự kiện khớp")).to_be_visible()
            assert trace_ids(page)=={"TYPE01","SPEC01"}
            exp.focus();page.keyboard.press("Enter")
            expect(page.locator("table").filter(has_text="Sự kiện khớp")).to_be_hidden()
            page.keyboard.press("Shift+Tab")
            assert page.evaluate("()=>document.activeElement!==document.body")
            return "keyboard selected Laptop, submitted, opened and closed trace, reverse Tab"
        record("E26_keyboard_choice_and_trace",keyboard_choices_and_trace)
    finally:
        browser.close();stop(proc)
        assert (ROOT/"data"/"knowledge_base.json").read_bytes()==KB
        output="browser-audit-selected-results.json" if SELECTED_CASES else "browser-audit-results.json"
        (STATE/output).write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding="utf-8")
        print("SUMMARY",len(results),sum(x["status"]=="PASS" for x in results),flush=True)
observed=[x["case"].split("_",1)[0] for x in results]
assert observed and len(set(observed))==len(observed)
assert set(observed)==(SELECTED_CASES or {f"E{i:02}" for i in range(1,27)}|{"M01","M02"}),observed
if any(x["status"] != "PASS" for x in results):
    raise SystemExit(1)
