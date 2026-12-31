import asyncio
import csv
import io
import math
import json
import re
from datetime import date, datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen
import pandas as pd

DATE_KEYS=["date","datetime","timestamp","ch_timestamp","mtimestamp","tradedate","trade_date"]
CLOSE_KEYS=["close","close_price","last","last_price","ch_closing_price","close_price","closingprice"]
VOLUME_KEYS=["volume","total_traded_quantity","quantity","ch_tot_traded_qty","tottrdqty","traded_qty"]
SYMBOL_KEYS=["symbol","ticker","ch_symbol"]
NSE_ANNOUNCEMENTS_URL="https://www.nseindia.com/api/corporate-announcements"
NSE_ANNOUNCEMENTS_PAGE="https://www.nseindia.com/companies-listing/corporate-filings-announcements"
NIFTY50_CONSTITUENTS_URL="https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"
GOVERNANCE_ISSUE_TERMS=(
    "fraud","scam","misconduct","whistleblower","forensic audit",
    "accounting irregularity","audit qualification","qualified opinion",
    "non-compliance","noncompliance","regulatory violation","violation of",
    "penalty","penalized","fine","corruption","bribery","investigation",
    "investigated","show cause","enforcement","governance failure",
    "governance issue","auditor resignation","resignation of auditor",
    "insider trading violation","contravention of insider trading",
    "contravention","sebi order","class action","shareholder complaint",
    "director resignation","resignation of director","auditor resigned",
    "director removed","adjudication order","sebi action","sebi penalty",
    "shareholder grievance","investor grievance",
)

def _key(row, candidates):
    lookup={str(k).lower():k for k in row}
    return next((lookup[k.lower()] for k in candidates if k.lower() in lookup),None)

def _extract_payload(result):
    if isinstance(result,(dict,list)):
        return result
    payload=getattr(result,"structuredContent",None)
    if payload is not None:
        return payload
    for item in getattr(result,"content",[]) or []:
        raw=getattr(item,"text",None)
        if raw:
            try: return json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError("NSE returned non-JSON text instead of market data.") from exc
    if hasattr(result,"model_dump"):
        payload=result.model_dump()
        if isinstance(payload,dict) and "structuredContent" in payload:
            return payload["structuredContent"]
    raise ValueError("NSE response contained no structured market data or JSON text.")

async def lookup_symbols(query,connection,tools):
    tool=next((item for item in tools if item["name"]=="nse_lookup_symbol"),None)
    if tool is None:
        raise RuntimeError("NSE symbol lookup is unavailable. Run Stage 2 to inspect discovered tools.")
    properties=(tool.get("inputSchema") or {}).get("properties",{})
    query_field=next((field for field in properties if field.lower()=="query"),None)
    if query_field is None:
        raise RuntimeError(f"NSE symbol lookup schema has no query field: {tool['name']}")

    terms=[]
    for term in [query.strip(),*query.split()]:
        if len(term)>1 and term.lower() not in {item.lower() for item in terms}:
            terms.append(term)
    for term in terms:
        result=await connection.call_tool(tool["server"],tool["name"],{query_field:term})
        if getattr(result,"isError",False):
            raise RuntimeError(f"NSE tool {tool['name']} returned an error: {result}")
        payload=_extract_payload(result)
        if isinstance(payload,dict) and payload.get("error"):
            raise RuntimeError(f"NSE symbol lookup failed for {term!r}: {payload['error']}")
        if not isinstance(payload,dict) or not isinstance(payload.get("symbols"),list):
            raise ValueError(f"NSE symbol lookup returned an unsupported response for {term!r}.")
        matches=[
            symbol.strip().upper()
            for symbol in payload["symbols"]
            if isinstance(symbol,str) and symbol.strip()
        ]
        if matches:
            return list(dict.fromkeys(matches))[:50]
    return []

def normalize_market_data(result, symbol):
    payload=_extract_payload(result)
    if isinstance(payload,dict) and "structuredContent" in payload: payload=payload["structuredContent"]
    if isinstance(payload,dict) and payload.get("error"):
        detail=str(payload["error"])
        if payload.get("hint"): detail+=f" Hint: {payload['hint']}"
        raise ValueError(f"NSE history request failed for {symbol}: {detail}")
    if isinstance(payload,dict):
        for k in ["data","records","result","historicalData","equity"]:
            if k in payload: payload=payload[k]; break
    if isinstance(payload,dict): payload=[payload]
    if not isinstance(payload,list): raise ValueError(f"Unsupported response shape for {symbol}: {type(payload).__name__}")
    rows=[]
    for r in payload:
        if not isinstance(r,dict): continue
        dk,ck,vk=_key(r,DATE_KEYS),_key(r,CLOSE_KEYS),_key(r,VOLUME_KEYS)
        if not dk or not ck: continue
        sk=_key(r,SYMBOL_KEYS)
        if sk and str(r[sk]).upper()!=symbol.upper(): continue
        rows.append({"date":r[dk],"close":r[ck],"volume":r[vk] if vk else 0})
    if not rows:
        raise ValueError(f"No date/close records recognized for {symbol}. Inspect the MCP payload and extend key aliases.")
    df=pd.DataFrame(rows)
    df["date"]=pd.to_datetime(df["date"],errors="coerce",format="mixed",dayfirst=True)
    for c in ["close","volume"]: df[c]=pd.to_numeric(df[c].astype(str).str.replace(",",""),errors="coerce")
    return df.dropna(subset=["date","close"]).query("close > 0").sort_values("date").drop_duplicates("date").reset_index(drop=True)

def build_tool_arguments(tool,symbol,days):
    props=(tool.get("inputSchema") or {}).get("properties",{})
    required=(tool.get("inputSchema") or {}).get("required",[])
    args={}; start=(date.today()-timedelta(days=days)).isoformat(); end=date.today().isoformat()
    for name,spec in props.items():
        n=name.lower()
        if any(k in n for k in ["symbol","ticker","security"]): args[name]=symbol
        elif any(k in n for k in ["from","start","begin"]): args[name]=start
        elif any(k in n for k in ["to","end"]): args[name]=end
        elif n=="months": args[name]=min(3,max(1,(days+29)//30))
        elif any(k in n for k in ["period","days","limit","count"]): args[name]=days
        elif "date" in n: args[name]=start
        elif spec.get("type")=="boolean": args[name]=False
    missing=[x for x in required if x not in args]
    if missing: raise ValueError(f"Cannot infer required fields {missing} for {tool['name']}; inspect Stage 2 schema.")
    return args

def choose_history_tool(tools, llm_choice=None):
    preferred=next((x for x in tools if x["name"]=="get_stock_history"),None)
    if preferred: return preferred
    if llm_choice:
        t=next((x for x in tools if x["name"]==llm_choice.get("tool_name") and x["server"]==llm_choice.get("server")),None)
        if t: return t
    ranked=[]
    for t in tools:
        d=(t["name"]+" "+t["description"]).lower()
        score=sum(w in d for w in ["historical","history","equity","price","bhavcopy","security"])
        if any(w in d for w in ["index","market breadth","top gainer","top loser"]): score-=2
        if score: ranked.append((score,t))
    if not ranked: raise RuntimeError("No historical equity-price tool found. Inspect Stage 2 tool catalogue.")
    return sorted(ranked,key=lambda x:x[0],reverse=True)[0][1]

async def fetch_symbol(symbol,days,connection,tools,llm_choice=None):
    tool=choose_history_tool(tools,llm_choice)
    if tool["name"]=="get_stock_history":
        start_date=date.today()-timedelta(days=days)
        end_date=date.today()
        chunks=[]
        max_pages=(days+89)//90+2
        for _ in range(max_pages):
            args=build_tool_arguments(tool,symbol,days)
            for field in (tool.get("inputSchema",{}).get("properties",{}) or {}):
                if any(k in field.lower() for k in ["symbol","ticker","security"]): args[field]=symbol
                elif any(k in field.lower() for k in ["to","end"]): args[field]=end_date.isoformat()
                elif field.lower()=="months": args[field]=3
            result=await connection.call_tool(tool["server"],tool["name"],args)
            if getattr(result,"isError",False): raise RuntimeError(f"NSE tool {tool['name']} returned an error: {result}")
            payload=_extract_payload(result)
            try:
                chunk=normalize_market_data(payload,symbol)
            except ValueError as error:
                if chunks and re.search(r"\bsymbol not found\b",str(error),re.IGNORECASE):
                    break
                raise
            chunks.append(chunk)
            if chunk["date"].min().date()<=start_date: break
            next_end=payload.get("next_end_date") if isinstance(payload,dict) else None
            if not next_end: break
            next_date=date.fromisoformat(next_end)
            if next_date>=end_date: raise RuntimeError(f"NSE tool {tool['name']} returned a non-advancing next_end_date: {next_end}")
            end_date=next_date
        df=pd.concat(chunks,ignore_index=True)
        df=df[df["date"]>=pd.Timestamp(start_date)]
        return df.sort_values("date").drop_duplicates("date").reset_index(drop=True),tool
    args=(llm_choice or {}).get("arguments") or build_tool_arguments(tool,symbol,days)
    for field in (tool.get("inputSchema",{}).get("properties",{}) or {}):
        if any(k in field.lower() for k in ["symbol","ticker","security"]): args[field]=symbol
    result=await connection.call_tool(tool["server"],tool["name"],args)
    if getattr(result,"isError",False): raise RuntimeError(f"NSE tool {tool['name']} returned an error: {result}")
    return normalize_market_data(result,symbol),tool

def _normalize_search_text(value):
    return re.sub(r"[^a-z0-9]+"," ",str(value or "").casefold()).strip()

def _official_filing_url(value):
    if not isinstance(value,str):
        return None
    parsed=urlparse(value)
    if parsed.scheme!="https" or parsed.hostname not in {"nsearchives.nseindia.com","www.nseindia.com"}:
        return None
    return value

def normalize_governance_announcements(payload,symbol):
    if not isinstance(payload,list):
        raise ValueError("NSE corporate-announcements response was not a list.")
    announcements=[]
    wanted=symbol.upper()
    normalized_terms=[_normalize_search_text(term) for term in GOVERNANCE_ISSUE_TERMS]
    for row in payload:
        if not isinstance(row,dict) or str(row.get("symbol") or "").upper()!=wanted:
            continue
        searchable=_normalize_search_text(
            " ".join(str(row.get(key) or "") for key in ("desc","attchmntText","voiceSummary"))
        )
        matched_terms=[term for term,normalized in zip(GOVERNANCE_ISSUE_TERMS,normalized_terms)
                       if normalized and f" {normalized} " in f" {searchable} "]
        if not matched_terms:
            continue
        filing_text=str(row.get("attchmntText") or "").strip()
        nse_summary=str(row.get("voiceSummary") or "").strip()
        announcements.append({
            "symbol":wanted,
            "company_name":str(row.get("sm_name") or wanted),
            "date":str(row.get("an_dt") or row.get("exchdisstime") or ""),
            "category":str(row.get("desc") or "NSE disclosure"),
            "summary":nse_summary or filing_text or str(row.get("desc") or ""),
            "summary_source":"NSE-provided summary" if nse_summary else "NSE filing description",
            "matched_terms":matched_terms,
            "filing_url":_official_filing_url(row.get("attchmntFile")),
            "sort_date":str(row.get("sort_date") or ""),
        })
    announcements.sort(key=lambda item:item["sort_date"],reverse=True)
    total_matches=len(announcements)
    return {
        "announcements_checked":len(payload),
        "matches_found":total_matches,
        "disclosures":announcements[:50],
    }

def _fetch_nse_announcements(symbol,start_date,end_date):
    params=urlencode({
        "index":"equities",
        "symbol":symbol,
        "from_date":start_date.strftime("%d-%m-%Y"),
        "to_date":end_date.strftime("%d-%m-%Y"),
    })
    request=Request(
        f"{NSE_ANNOUNCEMENTS_URL}?{params}",
        headers={
            "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
            "Accept":"application/json, text/plain, */*",
            "Referer":NSE_ANNOUNCEMENTS_PAGE,
        },
    )
    try:
        with urlopen(request,timeout=30) as response:
            payload=json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"NSE corporate-announcements request failed with HTTP {exc.code}.") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not reach NSE corporate announcements: {exc}") from exc
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:
        raise ValueError("NSE corporate-announcements response was not valid UTF-8 JSON.") from exc
    return payload

async def fetch_governance_announcements(symbol,start_date,end_date):
    payload=await asyncio.to_thread(_fetch_nse_announcements,symbol,start_date,end_date)
    return normalize_governance_announcements(payload,symbol)

def _fetch_nifty50_constituents():
    request=Request(
        NIFTY50_CONSTITUENTS_URL,
        headers={
            "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
            "Accept":"text/csv,*/*",
            "Referer":"https://www.nseindia.com/",
        },
    )
    try:
        with urlopen(request,timeout=30) as response:
            content=response.read().decode("utf-8-sig")
    except HTTPError as exc:
        raise RuntimeError(f"NSE Nifty 50 constituent request failed with HTTP {exc.code}.") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not reach the NSE Nifty 50 constituent file: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError("NSE Nifty 50 constituent file was not valid UTF-8 CSV.") from exc

    reader=csv.DictReader(io.StringIO(content))
    if not reader.fieldnames or not {"Symbol","Company Name"}.issubset(reader.fieldnames):
        raise ValueError("NSE Nifty 50 constituent file is missing Symbol or Company Name columns.")
    constituents=[]
    seen=set()
    for row in reader:
        symbol=(row.get("Symbol") or "").strip().upper()
        if not symbol or symbol in seen or (row.get("Series") or "EQ").strip().upper()!="EQ":
            continue
        seen.add(symbol)
        constituents.append({
            "symbol":symbol,
            "company_name":(row.get("Company Name") or symbol).strip(),
        })
    if not constituents:
        raise ValueError("NSE returned no Nifty 50 equity constituents.")
    return constituents

async def fetch_nifty50_constituents():
    return await asyncio.to_thread(_fetch_nifty50_constituents)

def _market_payload(result,label):
    payload=_extract_payload(result)
    if isinstance(payload,dict) and isinstance(payload.get("data"),dict):
        payload=payload["data"]
    if not isinstance(payload,dict):
        raise ValueError(f"NSE {label} response was not an object.")
    if payload.get("error"):
        raise ValueError(f"NSE {label} request failed: {payload['error']}")
    return payload

def _market_number(value,label):
    if value is None:
        return None
    try:
        number=float(value)
    except (TypeError,ValueError) as exc:
        raise ValueError(f"NSE {label} value was not numeric.") from exc
    if not math.isfinite(number):
        raise ValueError(f"NSE {label} value was not finite.")
    return number

def _market_count(value,label):
    number=_market_number(value,label)
    if number is None or number < 0 or not number.is_integer():
        raise ValueError(f"NSE {label} count was missing or invalid.")
    return int(number)

def normalize_top_by_volume(result):
    payload=_market_payload(result,"top-by-volume")
    try:
        as_of_date=str(payload["date"])
        rows=payload["stocks"]
    except KeyError as exc:
        raise ValueError(f"NSE top-by-volume response is missing {exc.args[0]}.") from exc
    if not as_of_date or not isinstance(rows,list):
        raise ValueError("NSE top-by-volume response did not include a date and stock list.")
    stocks=[]
    for row in rows:
        if not isinstance(row,dict):
            continue
        symbol=row.get("symbol")
        if not isinstance(symbol,str) or not symbol.strip():
            continue
        stocks.append({
            "symbol":symbol.strip().upper(),
            "volume":_market_count(row.get("volume"),"traded volume"),
            "price_change_pct":_market_number(row.get("pct_change"),"price change percent"),
            "series":str(row.get("series") or ""),
        })
    if not stocks:
        raise ValueError("NSE top-by-volume response contained no usable stock records.")
    return {"date":as_of_date,"stocks":stocks}

def normalize_top_by_turnover(result):
    payload=_market_payload(result,"top-by-turnover")
    try:
        as_of_date=str(payload["date"])
        rows=payload["stocks"]
    except KeyError as exc:
        raise ValueError(f"NSE top-by-turnover response is missing {exc.args[0]}.") from exc
    if not as_of_date or not isinstance(rows,list):
        raise ValueError("NSE top-by-turnover response did not include a date and stock list.")
    stocks=[]
    incomplete_count=0
    for row in rows:
        if not isinstance(row,dict):
            incomplete_count+=1
            continue
        symbol=row.get("symbol")
        traded_value=_market_number(
            row.get("traded_value",row.get("turnover")),
            "traded value",
        )
        if not isinstance(symbol,str) or not symbol.strip() or traded_value is None:
            incomplete_count+=1
            continue
        stocks.append({
            "symbol":symbol.strip().upper(),
            "traded_value":traded_value,
            "series":str(row.get("series") or ""),
        })
    if not stocks:
        raise ValueError("NSE top-by-turnover response contained no usable stock records.")
    return {
        "date":as_of_date,
        "requested_date":str(payload.get("requested_date") or ""),
        "stocks":stocks,
        "incomplete_count":incomplete_count,
    }

def normalize_volume_analysis(result,symbol):
    payload=_market_payload(result,"volume-analysis")
    returned_symbol=str(payload.get("symbol") or symbol).strip().upper()
    if returned_symbol!=symbol.strip().upper():
        raise ValueError(
            f"NSE volume analysis returned {returned_symbol} when {symbol.upper()} was requested."
        )
    try:
        average_volume=_market_number(payload["avg_volume"],"average volume")
        last_volume=_market_count(payload["last_volume"],"latest volume")
        last_vs_average_pct=_market_number(
            payload["last_vs_avg_pct"],
            "latest volume change percent",
        )
        spike_days=_market_count(payload["volume_spike_days"],"volume spike days")
        recent_days=payload["recent_5_days"]
    except KeyError as exc:
        raise ValueError(f"NSE volume-analysis response is missing {exc.args[0]}.") from exc
    if average_volume is None or average_volume<=0:
        raise ValueError("NSE volume-analysis response did not include a positive average volume.")
    if not isinstance(recent_days,list) or not recent_days or not isinstance(recent_days[-1],dict):
        raise ValueError("NSE volume-analysis response did not include a latest daily volume date.")
    latest_date=recent_days[-1].get("date")
    if not isinstance(latest_date,str) or not latest_date.strip():
        raise ValueError("NSE volume-analysis response did not include a latest daily volume date.")
    return {
        "symbol":returned_symbol,
        "average_volume":average_volume,
        "last_volume":last_volume,
        "last_vs_average_pct":last_vs_average_pct,
        "volume_spike_days":spike_days,
        "date":latest_date,
    }

def normalize_live_equity_stocks(result):
    payload=_market_payload(result,"live-equity")
    try:
        updated_at=str(payload["updatedAt"])
        returned=_market_count(payload["returned"],"live equity returned")
        rows=payload["stocks"]
    except KeyError as exc:
        raise ValueError(f"NSE live-equity response is missing {exc.args[0]}.") from exc
    if not updated_at or not isinstance(rows,list):
        raise ValueError("NSE live-equity response did not include an update time and stock list.")
    stocks=[]
    incomplete_count=0
    for row in rows:
        if not isinstance(row,dict):
            incomplete_count+=1
            continue
        symbol=row.get("symbol")
        if not isinstance(symbol,str) or not symbol.strip():
            incomplete_count+=1
            continue
        price=_market_number(row.get("lastTradedPrice"),"last traded price")
        high=_market_number(row.get("fiftyTwoWeekHigh"),"52-week high")
        low=_market_number(row.get("fiftyTwoWeekLow"),"52-week low")
        if price is None or high is None or price<=0 or high<=0:
            incomplete_count+=1
            continue
        stocks.append({
            "symbol":symbol.strip().upper(),
            "series":str(row.get("series") or ""),
            "last_price":price,
            "high_52_week":high,
            "low_52_week":low,
        })
    return {
        "updated_at":updated_at,
        "returned":returned,
        "stocks":stocks,
        "incomplete_count":incomplete_count,
    }

def normalize_market_breadth(result):
    payload=_market_payload(result,"market-breadth")
    try:
        breadth={
            "date":str(payload["date"]),
            "total_stocks":_market_count(payload["total_stocks"],"total stocks"),
            "advances":_market_count(payload["advances"],"advances"),
            "declines":_market_count(payload["declines"],"declines"),
            "unchanged":_market_count(payload["unchanged"],"unchanged"),
            "ad_ratio":_market_number(payload.get("ad_ratio"),"advance/decline ratio"),
            "total_volume":(
                _market_count(payload["total_volume"],"total volume")
                if payload.get("total_volume") is not None
                else None
            ),
        }
    except KeyError as exc:
        raise ValueError(f"NSE market-breadth response is missing {exc.args[0]}.") from exc
    if not breadth["date"]:
        raise ValueError("NSE market-breadth response did not include a date.")
    return breadth

def _market_summary_date(raw_date,raw_timestamp):
    candidates=[
        (raw_date,"%A, %d %B %Y"),
        (raw_timestamp,"%d-%b-%Y %H:%M:%S"),
    ]
    for value,format_string in candidates:
        if not isinstance(value,str):
            continue
        try:
            return datetime.strptime(value,format_string).date().isoformat()
        except ValueError:
            continue
    return None

def _market_quote(value,label):
    if not isinstance(value,dict):
        return None
    return {
        "name":str(value.get("name") or label),
        "last":_market_number(value.get("last"),f"{label} last value"),
        "change":_market_number(value.get("change"),f"{label} change"),
        "change_pct":_market_number(value.get("percChange"),f"{label} percent change"),
    }

def _market_counts(value,fields,label):
    if not isinstance(value,dict):
        return None
    return {
        name:(
            _market_count(value[key],f"{label} {name}")
            if value.get(key) is not None
            else None
        )
        for name,key in fields.items()
    }

def normalize_market_wrap(result):
    payload=_market_payload(result,"market-wrap")
    raw_date=payload.get("date")
    raw_timestamp=payload.get("nseTimestamp")
    warning_values=payload.get("warning") or []
    if isinstance(warning_values,str):
        warning_values=[warning_values]
    return {
        "date_label":str(raw_date) if raw_date else None,
        "session_date":_market_summary_date(raw_date,raw_timestamp),
        "nse_timestamp":str(raw_timestamp) if raw_timestamp else None,
        "final":payload.get("final") if isinstance(payload.get("final"),bool) else None,
        "nifty50":_market_quote(payload.get("benchmark"),"Nifty 50"),
        "india_vix":_market_quote(payload.get("vix"),"India VIX"),
        "mainboard":_market_counts(
            payload.get("stocks"),
            {
                "total":"count",
                "advances":"advanced",
                "declines":"declined",
                "unchanged":"unchanged",
            },
            "mainboard",
        ),
        "equity_indices":_market_counts(
            payload.get("equityIndices"),
            {
                "total":"count",
                "advances":"rose",
                "declines":"fell",
                "unchanged":"unchanged",
            },
            "equity-index",
        ),
        "warnings":[str(value) for value in warning_values if value],
        "not_available":[
            str(value) for value in payload.get("notAvailable",[]) if value
        ],
    }

def normalize_stock_vs_index(result,symbol,company_name):
    payload=_extract_payload(result)
    if isinstance(payload,dict) and payload.get("error"):
        raise ValueError(str(payload["error"]))
    if isinstance(payload,dict) and isinstance(payload.get("data"),dict):
        payload=payload["data"]
    if not isinstance(payload,dict):
        raise ValueError(f"NSE stock-vs-index result for {symbol} was not an object.")
    stock=payload.get("stock")
    index=payload.get("index")
    if not isinstance(stock,dict) or not isinstance(index,dict):
        raise ValueError(f"NSE stock-vs-index result for {symbol} is missing stock or index data.")
    try:
        stock_return=float(stock["return_pct"])
        index_return=float(index["return_pct"])
        outperformance=float(payload["outperformance_pct_points"])
        base_date=str(payload["base_date"])
        end_date=str(payload["date"])
    except (KeyError,TypeError,ValueError) as exc:
        raise ValueError(f"NSE stock-vs-index result for {symbol} has incomplete return data.") from exc
    warning_values=payload.get("warnings") or payload.get("other_corporate_actions") or []
    if payload.get("warning"):
        warning_values=[*warning_values,payload["warning"]] if isinstance(warning_values,list) else [warning_values,payload["warning"]]
    if isinstance(warning_values,str):
        warning_values=[warning_values]
    return {
        "symbol":symbol,
        "company_name":company_name,
        "stock_return_pct":stock_return,
        "nifty_return_pct":index_return,
        "outperformance_pct_points":outperformance,
        "base_date":base_date,
        "end_date":end_date,
        "daily_observations":payload.get("daily_observations"),
        "corporate_actions_applied":payload.get("corporate_actions_applied") or [],
        "warnings":[str(value) for value in warning_values if value],
    }
