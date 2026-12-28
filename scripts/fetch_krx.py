#!/usr/bin/env python3
"""KRX 정보데이터시스템에서 ETF 전종목 기본정보(MDCSTAT04601)·전종목 시세(MDCSTAT04301)를
엑셀 없이 JSON으로 직접 수집한다. 컬럼명은 KRX 엑셀 다운로드와 동일한 한글 헤더로 변환한다.

사용: python scripts/fetch_krx.py [--date YYYYMMDD] [--out DIR]
로그인 없이 조회한다 (KRX 가 2026-12-25 로그인을 폐지하고 회원정보를 파기함). 자격증명 불필요.
"""
import argparse, datetime as dt, json, os, sys, time
import requests

URL_JSON = "https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://data.krx.co.kr/contents/MDC/MDI/outerLoader/index.cmd",
    "X-Requested-With": "XMLHttpRequest",
}

# KRX JSON 컬럼 → 엑셀 헤더
BASIC_MAP = [
    ("ISU_CD", "표준코드"), ("ISU_SRT_CD", "단축코드"), ("ISU_NM", "한글종목명"), ("ISU_ABBRV", "한글종목약명"),
    ("ISU_ENG_NM", "영문종목명"), ("LIST_DD", "상장일"), ("ETF_OBJ_IDX_NM", "기초지수명"), ("IDX_CALC_INST_NM1", "지수산출기관"),
    ("IDX_CALC_INST_NM2", "추적배수"), ("ETF_REPLICA_METHD_TP_CD", "복제방법"), ("IDX_MKT_CLSS_NM", "기초시장분류"),
    ("IDX_ASST_CLSS_NM", "기초자산분류"), ("LIST_SHRS", "상장좌수"), ("COM_ABBRV", "운용사"), ("CU_QTY", "CU수량"),
    ("ETF_TOT_FEE", "총보수"), ("TAX_TP_CD", "과세유형"),
]
PRICE_MAP = [
    ("ISU_SRT_CD", "종목코드"), ("ISU_ABBRV", "종목명"), ("TDD_CLSPRC", "종가"), ("CMPPREVDD_PRC", "대비"), ("FLUC_RT", "등락률"),
    ("NAV", "순자산가치(NAV)"), ("TDD_OPNPRC", "시가"), ("TDD_HGPRC", "고가"), ("TDD_LWPRC", "저가"), ("ACC_TRDVOL", "거래량"),
    ("ACC_TRDVAL", "거래대금"), ("MKTCAP", "시가총액"), ("INVSTASST_NETASST_TOTAMT", "순자산총액"), ("LIST_SHRS", "상장좌수"),
    ("IDX_IND_NM", "기초지수_지수명"), ("OBJ_STKPRC_IDX", "기초지수_종가"), ("CMPPREVDD_IDX", "기초지수_대비"), ("FLUC_RT1", "기초지수_등락률"),
]

def get_json(session, bld, **params):
    data = {"bld": bld, "locale": "ko_KR", "csvxls_isNo": "false", "share": "1", "money": "1"}
    data.update(params)
    r = session.post(URL_JSON, data=data, headers=HEADERS, timeout=60)
    r.raise_for_status()
    if not r.text.strip():
        raise RuntimeError(f"빈 응답 bld={bld}")
    return r.json()

def remap(rows, mapping):
    out = []
    for row in rows:
        o = {}
        for src, dst in mapping:
            o[dst] = row.get(src)
        out.append(o)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None, help="시세 기준일 YYYYMMDD (기본: 최근 거래일 자동)")
    ap.add_argument("--out", default=".", help="저장 폴더")
    a = ap.parse_args()

    s = requests.Session()
    basic = get_json(s, "dbms/MDC/STAT/standard/MDCSTAT04601")
    basic_rows = basic.get("output") or basic.get("OutBlock_1") or []
    if not basic_rows:
        print("기본정보 응답 비어 있음:", str(basic)[:200]); sys.exit(1)
    print(f"기본정보 {len(basic_rows)}종")

    # 시세: 지정일 → 없으면 오늘부터 거슬러 올라가며 종가가 있는 최근 거래일
    dates = [a.date] if a.date else [(dt.date.today() - dt.timedelta(days=i)).strftime("%Y%m%d") for i in range(0, 7)]
    price_rows, used = [], None
    for d in dates:
        pr = get_json(s, "dbms/MDC/STAT/standard/MDCSTAT04301", trdDd=d)
        rows = pr.get("output") or pr.get("OutBlock_1") or []
        nz = [r for r in rows if str(r.get("MKTCAP", "0")).replace(",", "") not in ("", "0", "-")]
        if rows and len(nz) > len(rows) * 0.5:
            price_rows, used = rows, d
            break
        time.sleep(0.5)
    if not price_rows:
        print("시세 응답 비어 있음"); sys.exit(1)
    print(f"시세 {len(price_rows)}종 (기준일 {used})")

    os.makedirs(a.out, exist_ok=True)
    stamp = used
    with open(os.path.join(a.out, f"krx_basic_{stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(remap(basic_rows, BASIC_MAP), f, ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, f"krx_price_{stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(remap(price_rows, PRICE_MAP), f, ensure_ascii=False, indent=1)
    print(f"저장: {a.out}/krx_basic_{stamp}.json, krx_price_{stamp}.json")

if __name__ == "__main__":
    main()
