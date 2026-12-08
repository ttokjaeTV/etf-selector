#!/usr/bin/env python3
"""KRX 직접수집 JSON(fetch_krx.py 산출물) + KOFIA 실부담비용 스냅샷으로 data/krx_etf_master.json 을 재빌드한다.

- 매칭 키: 단축코드. 기존 종목은 분류/플래그 보존, 메타·시세만 갱신
- 신규 종목: ETF_분류_마스터_룰셋 의사코드로 자동 분류 (+ --override JSON 으로 수동 지정)
- 총보수: KOFIA 총보수_kofia > --override expenseRatio > KRX > base 직전값. 그래도 0이면 끝에 ★ 경고
- 출력: indent=1, ensure_ascii=False, etfs[] 순서 = KRX 기본정보 행 순서

사용: python scripts/build_master.py --basic krx_basic_YYYYMMDD.json --price krx_price_YYYYMMDD.json \
        --kofia 실부담비용_YYYY-MM-DD.json --base /tmp/base.json --out data/krx_etf_master.json --date YYYY-MM-DD
"""
import argparse, json, re, sys

def num(s, default=0):
    if s is None: return default
    s = str(s).replace(",", "").strip()
    if s in ("", "-"): return default
    try:
        return float(s)
    except ValueError:
        return default

def base_fee(krx, override, prev):
    """KOFIA 보정 전 총보수(%). 없음·0 은 건너뛴다."""
    return round(num(override) or num(krx) or num(prev), 4)
assert [base_fee(None, None, 0.15), base_fee("0", None, 0.15), base_fee("0.07", None, 0.15), base_fee(None, 0.45, 0), base_fee(None, None, None)] == [0.15, 0.15, 0.07, 0.45, 0]

FIELD_ORDER = ["ticker","isin","name","fullName","englishName","fundHouse","brand","listingDate","indexName","market",
 "assetClass","replication","taxType","expenseRatio","marketCap","nav","tradingValue","group","groupName","region",
 "isCoveredCall","isLeveraged","isInverse","isTDF","isTRF","isTIF","isBondMix","isBondMixCC","isShortTerm","isActive",
 "isDividend","isHedged","isCarbon","isMixedAsset","isPensionSafeAsset","pensionTradable","specialTag"]
FLAGS = [f for f in FIELD_ORDER if f.startswith("is") and f != "isin"]

CC = re.compile(r"커버드콜|CC\b|타겟위클리|프리미엄|위클리커버드콜", re.I)

def classify(r):
    """룰셋 의사코드. r = 기본정보 행(엑셀 헤더). 반환 (group, flags dict, region)"""
    n = r["한글종목약명"]; asset = r["기초자산분류"]; mkt = r["기초시장분류"]; tax = r["과세유형"]
    f = {k: False for k in FLAGS}
    f["isCoveredCall"] = bool(CC.search(n))
    f["isLeveraged"] = "레버리지" in n or "2X" in n.upper() and "인버스" not in n
    f["isInverse"] = "인버스" in n
    f["isActive"] = "액티브" in n or "액티브" in r["복제방법"]
    f["isHedged"] = "(H)" in n or "헤지" in n
    f["isCarbon"] = "탄소" in n
    f["isTDF"] = "TDF" in n; f["isTRF"] = "TRF" in n; f["isTIF"] = "TIF" in n
    bondmix = bool(re.search(r"채권혼합|미국채혼합|국채혼합|채권플러스", n))
    region = "한국" if mkt == "국내" else region_of(n)
    g = None
    if bondmix and f["isCoveredCall"]: g = "G"; f["isBondMixCC"] = True; f["isPensionSafeAsset"] = True
    elif bondmix: g = "F"; f["isBondMix"] = True; f["isPensionSafeAsset"] = True; region = "미국" if mkt != "국내" or "미국채" in n else region
    elif "부동산" in tax: g = "K"  # KRX 값: 배당소득세(분리과세부동산ETF) / 비과세(분리과세부동산ETF)
    elif asset == "원자재" or "탄소배출권" in n: g = "L"
    elif re.search(r"TDF|TRF|TIF|우선증권|멀티에셋|자산배분|월간헤지|주식혼합", n):
        g = "M"; f["isMixedAsset"] = True
        if f["isTDF"] or f["isTIF"] or "TRF3070" in n: f["isPensionSafeAsset"] = True
        if f["isTDF"]: region = "기타"
    elif re.search(r"롱숏|ETF선물", n) and "미국달러" not in n: g = "N"
    elif "미국달러" in n or "미국머니마켓" in n or ("일본엔" in n and "선물" in n) or (asset == "통화" and mkt != "국내"): g = "J"
    elif re.search(r"CD금리|KOFR|머니마켓|단기채권|초단기채|단기금리|CD1년", n): g = "I"; f["isShortTerm"] = True; f["isPensionSafeAsset"] = True
    elif asset == "채권": g = "H"; f["isPensionSafeAsset"] = not (f["isLeveraged"] or f["isInverse"])  # 레버리지·인버스는 퇴직연금 매수 불가
    elif tax == "비과세":
        g = "A2" if re.search(r"고배당|배당|주주환원|주주가치", n) else "A1"
        f["isDividend"] = g == "A2"
    elif asset == "주식" and mkt in ("해외", "국내&해외"): g = "E" if f["isCoveredCall"] else "D"
    elif asset == "주식" and mkt == "국내": g = "C" if f["isCoveredCall"] else "B"
    else: g = "_애매"
    return g, f, region

def region_of(n):
    for k, v in [("미국", "미국"), ("중국", "중국"), ("차이나", "중국"), ("일본", "일본"), ("인도", "인도"), ("유럽", "유럽"),
                 ("베트남", "베트남"), ("대만", "대만"), ("글로벌", "글로벌"), ("선진국", "글로벌"), ("신흥국", "신흥국"), ("코리아", "한국")]:
        if k in n: return v
    return "글로벌"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--basic", required=True); ap.add_argument("--price", required=True)
    ap.add_argument("--kofia", required=True); ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--date", required=True)
    ap.add_argument("--override", default=None, help="수동 지정 JSON {ticker:{group,region,flags...(신규만), expenseRatio(전종목)}}")
    ap.add_argument("--changelog", default=None)
    a = ap.parse_args()

    basic = json.load(open(a.basic, encoding="utf-8")); price = {r["종목코드"]: r for r in json.load(open(a.price, encoding="utf-8"))}
    kof = json.load(open(a.kofia, encoding="utf-8")); kdata = kof["data"]; kbasis = kof["meta"]["basis"]
    base = json.load(open(a.base, encoding="utf-8")); old = {e["ticker"]: e for e in base["etfs"]}
    ov = json.load(open(a.override, encoding="utf-8")) if a.override else {}
    group_names = {k: v["name"] for k, v in base["groups"].items()}

    etfs, new, gone, kofia_fix, no_kofia, no_price, kept = [], [], [], [], [], [], []
    for r in basic:
        t = r["단축코드"]; p = price.get(t); o = ov.get(t, {})
        if "expenseRatio" in o and not 0 < num(o["expenseRatio"]) < 5:
            sys.exit(f"override expenseRatio 오류: {t} {o['expenseRatio']!r} (% 단위 숫자, 0 초과 5 미만)")
        fee = base_fee(r["총보수"], o.get("expenseRatio"), old.get(t, {}).get("expenseRatio"))
        meta = dict(isin=r["표준코드"], name=r["한글종목약명"], fullName=r["한글종목명"], englishName=r["영문종목명"],
                    listingDate=r["상장일"], indexName=r["기초지수명"], market=r["기초시장분류"], assetClass=r["기초자산분류"],
                    replication=r["복제방법"], taxType=r["과세유형"], fundHouse=r["운용사"], expenseRatio=fee)
        if p:
            mc = int(num(p["시가총액"])); nav = int(round(num(p["순자산가치(NAV)"]) * num(p["상장좌수"]))); tv = int(num(p["거래대금"]))
        else:
            mc = nav = tv = 0; no_price.append((t, r["한글종목약명"], r["상장일"]))
        if t in old:
            e = dict(old[t]); e.update(meta); e.update(marketCap=mc, nav=nav, tradingValue=tv)
            e["groupName"] = group_names.get(e.get("group"), e.get("groupName"))  # 그룹명은 groups 정의 하나로 통일
        else:
            g, f, region = classify(r)
            g = o.get("group", g); region = o.get("region", region)
            for k in FLAGS:
                if k in o: f[k] = o[k]
            brand = o.get("brand", r["한글종목약명"].split()[0])
            e = dict(ticker=t, **meta, brand=brand, marketCap=mc, nav=nav, tradingValue=tv, group=g,
                     groupName=group_names.get(g, g), region=region, **f,
                     pensionTradable=o.get("pensionTradable", not (f["isLeveraged"] or f["isInverse"])),
                     specialTag=o.get("specialTag", "TDF (적격)" if f["isTDF"] else None))
            new.append(e)
        # KOFIA 총보수 보정
        k = kdata.get(t)
        if k and k.get("총보수_kofia") not in (None, 0):
            kv = round(float(k["총보수_kofia"]), 4)
            if abs(kv - e["expenseRatio"]) > 1e-9:
                kofia_fix.append((t, e["name"], e["expenseRatio"], kv)); e["expenseRatio"] = kv
        else:
            if t not in old or not k:
                no_kofia.append((t, e["name"]))
            if t in old and fee and not num(r["총보수"]) and "expenseRatio" not in o:
                kept.append(t)
        # 필드 순서 정규화 (기존 종목의 추가 필드는 뒤에 유지)
        ordered = {k: e[k] for k in FIELD_ORDER if k in e}
        ordered.update({k: v for k, v in e.items() if k not in ordered})
        etfs.append(ordered)
    present = {r["단축코드"] for r in basic}
    gone = [(t, old[t]["name"], old[t]["group"]) for t in old if t not in present]

    # groupStats
    gs = {}
    for e in etfs:
        g = gs.setdefault(e["group"], {"count": 0, "totalMarketCap": 0}); g["count"] += 1; g["totalMarketCap"] += e["marketCap"]
    base["groupStats"] = {k: gs.get(k, {"count": 0, "totalMarketCap": 0}) for k in base["groupStats"]}
    for k in gs:
        if k not in base["groupStats"]: base["groupStats"][k] = gs[k]
    base["etfs"] = etfs
    base["meta"]["dataDate"] = a.date; base["meta"]["lastUpdate"] = a.date; base["meta"]["totalETFs"] = len(etfs)
    base["meta"]["expenseRatioSource"] = f"KOFIA 공시 {kbasis} 우선, 미수록은 KRX 기본정보(값이 없으면 직전값 유지·신규는 수동 확인)"
    if a.changelog: base["meta"]["changeLog"].append({"date": a.date, "change": a.changelog})

    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False, indent=1)

    print(f"총 {len(etfs)}종 / 신규 {len(new)} / 폐지 {len(gone)} / KOFIA 보정 {len(kofia_fix)} / KOFIA 미수록 {len(no_kofia)} / 총보수 직전값 유지 {len(kept)} / 시세없음 {len(no_price)}")
    for e in new: print("  NEW", e["ticker"], e["name"], "→", e["group"], e["region"], {k for k in FLAGS if e[k]})
    for g in gone: print("  GONE", *g)
    for x in kofia_fix: print("  FEE", *x)
    for x in no_kofia: print("  NOKOFIA", *x)
    for x in no_price: print("  NOPRICE", *x)
    zero = [e for e in etfs if not e["expenseRatio"]]
    if zero:
        print(f"★★★ 총보수 0: {len(zero)}종. 상장 기사로 확인해 --override 의 expenseRatio 로 지정 ★★★")
        for e in zero: print("  ZEROFEE", e["ticker"], e["name"], "(기존)" if e["ticker"] in old else "(신규)")
    amb = [e for e in new if e["group"] == "_애매"]
    if amb: print("★ 애매 분류 있음 — override 필요"); sys.exit(2)

if __name__ == "__main__":
    main()
