import asyncio
import json
import re
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from .mcp_client import NSEConnection
from .nse_data import (
    fetch_governance_announcements,
    fetch_nifty50_constituents,
    fetch_symbol,
    lookup_symbols,
    normalize_market_breadth,
    normalize_market_wrap,
    normalize_live_equity_stocks,
    normalize_top_by_turnover,
    normalize_stock_vs_index,
    normalize_top_by_volume,
    normalize_volume_analysis,
    lookup_symbols,
)
from .query_parser import parse_period_months,parse_query,parse_turnover_date_range
from .analysis import calculate_metrics,compare_metrics
from .agent import (
    asks_for_both_market_directions,
    build_nse_tool_arguments,
    explain_with_llm,
    is_quarterly_results_query,
    is_market_status_query,
    requested_current_index_names,
    select_nse_data_tool,
    select_tool_with_llm,
)
from .settings import REPORTS_DIR,DISCLAIMER

_NSE_TIMEZONE=timezone(timedelta(hours=5,minutes=30))

class ResearchInputError(ValueError):
    pass

def _current_nse_time():
    return datetime.now(timezone.utc).astimezone(_NSE_TIMEZONE)

def _market_status_summary(data,now=None):
    checked_at=now or _current_nse_time()
    market_minutes=checked_at.hour*60+checked_at.minute
    in_regular_session=(
        checked_at.weekday()<5
        and 9*60+15<=market_minutes<15*60+30
    )
    live=data.get("live") if isinstance(data,dict) else None
    as_of=data.get("nseTimestamp") if isinstance(data,dict) else None
    if in_regular_session and live is True:
        status="Open"
        explanation="NSE's live open-bell feed reports an active trading session."
    elif in_regular_session:
        status="Unconfirmed"
        explanation=(
            "NSE's open-bell feed does not currently report live session data "
            "during regular market hours. The feed may be stale or the market "
            "may be closed for a holiday, so the current status cannot be confirmed."
        )
    else:
        status="Closed"
        explanation=(
            "The regular NSE market session is 09:15–15:30 IST, Monday to Friday; "
            "the current time is outside those hours."
        )
    if as_of:
        explanation+=f" Latest NSE feed timestamp: {as_of}."
    return {
        "status":status,
        "as_of":as_of,
        "checked_at":checked_at.strftime("%d-%b-%Y %H:%M:%S IST"),
        "live":live,
        "explanation":explanation,
    }

async def lookup_nse_symbols(query):
    if not query.strip():
        raise ValueError("Enter a company name or NSE ticker to search.")
    known_symbols=parse_query(query)["symbols"]
    if known_symbols:
        return known_symbols
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        if not tools:
            raise RuntimeError("No NSE MCP tools discovered. Check endpoint URLs/network and run Stage 2.")
        matches=await lookup_symbols(query,conn,tools)
        resolved=[]
        for symbol in matches:
            resolved.extend(parse_query(symbol)["symbols"] or [symbol])
        return list(dict.fromkeys(resolved))

async def run_research(query,symbols=None,period_days=365):
    parsed=parse_query(query,symbols)
    if not 30<=period_days<=1825: raise ResearchInputError("period_days must be between 30 and 1825")
    if parsed["investment_advice"]:
        return run_investment_advice_boundary(query)
    if parsed["benchmark_screen"]:
        months=parse_period_months(query,period_days)
        if not 1<=months<=24:
            raise ResearchInputError("NSE stock-vs-index screening supports periods from 1 to 24 months.")
        return await run_benchmark_screen(query,months)
    if parsed["governance"]:
        query_symbols=parse_query(query)["symbols"]
        symbols=query_symbols or parsed["symbols"]
        if not symbols:
            raise ResearchInputError(
                "For company-specific governance disclosures, include a recognized company name "
                "or optionally search and select its NSE ticker."
            )
        return await run_governance_research(query,symbols,period_days)
    if parsed["market_breadth"]:
        return await run_market_breadth(query)
    if parsed["near_52_week_high"]:
        return await run_52_week_high_screen(query,parsed["symbols"] or None)
    if parsed["turnover_screen"]:
        start_date,end_date=parse_turnover_date_range(query)
        return await run_turnover_screen(
            query,
            start_date,
            end_date,
            parsed["symbols"] or None,
        )
    if parsed["unusual_volume"]:
        return await run_unusual_volume_screen(query,parsed["symbols"] or None)
    if parsed["market_performance"]:
        months=parse_period_months(query,period_days)
        if not 1<=months<=24:
            raise ResearchInputError("NSE stock-vs-index screening supports periods from 1 to 24 months.")
        return await run_benchmark_screen(query,months,include_all=True)
    if parsed["symbols"] and any(
        parsed[intent]
        for intent in ("historical","moving_averages","volume","comparison")
    ):
        return await run_historical_research(
            query,
            parsed["symbols"],
            period_days,
        )
    return await run_dynamic_nse_research(
        query,
        parsed["symbols"] or None,
        period_days,
    )

def run_investment_advice_boundary(query):
    report={
        "report_type":"investment_advice_boundary",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "explanation":(
            "I can't identify stocks as worth investing in or recommend what to buy. "
            "I can show factual NSE data to support your own research; a price move, "
            "ranking or screen is not a recommendation."
        ),
        "alternatives":[
            "Show today's NSE top gainers or losers.",
            "Find stocks near their 52-week highs.",
            "Compare NSE stocks with Nifty over a chosen period.",
            "Review a selected company's price, volume or volatility data.",
        ],
        "disclaimer":DISCLAIMER,
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"research_boundary_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

async def run_historical_research(query,symbols,period_days):
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        if not tools:
            raise RuntimeError("No NSE MCP tools discovered. Check endpoint URLs/network and run Stage 2.")
        frames,metrics,used={},{},{}
        warnings=[]
        requested_start=date.today()-timedelta(days=period_days)
        for symbol in symbols:
            choice=select_tool_with_llm(query,symbol,tools)
            df,tool=await fetch_symbol(symbol,period_days,conn,tools,choice)
            available_start=df["date"].min().date()
            available_end=df["date"].max().date()
            if available_start-requested_start>timedelta(days=7):
                warnings.append(
                    f"{symbol}: requested history starts {requested_start.isoformat()}, "
                    f"but NSE returned records only from {available_start.isoformat()} "
                    f"to {available_end.isoformat()}. Metrics cover the {len(df)} "
                    "available trading session(s) only."
                )
            df,m=calculate_metrics(df)
            frames[symbol]=df
            metrics[symbol]=m
            used[symbol]={"server":tool["server"],"name":tool["name"]}
    comparison_frame=compare_metrics(frames) if len(frames)>1 else None
    comparison={}
    if comparison_frame is not None:
        for symbol in symbols:
            series=comparison_frame[symbol].dropna()
            if len(series):
                comparison[symbol]={
                    "normalized_start":100.0,
                    "normalized_latest":round(float(series.iloc[-1]),2),
                    "normalized_return_pct":round(float(series.iloc[-1])-100,2),
                }
    explanation=explain_with_llm(query,metrics,comparison)
    report={
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "symbols":symbols,
        "period_days":period_days,
        "tools_used":used,
        "metrics":metrics,
        "comparison":comparison,
        "warnings":warnings,
        "explanation":explanation,
        "disclaimer":DISCLAIMER,
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"research_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,frames,comparison_frame,str(path)

async def run_dynamic_nse_research(query,symbols,period_days):
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        if not tools: raise RuntimeError("No NSE MCP tools discovered. Check endpoint URLs/network and run Stage 2.")
        tool=select_nse_data_tool(query,tools,symbols)
        if tool is None:
            if is_market_status_query(query):
                raise ResearchInputError(
                    "The connected NSE MCP catalogue does not provide an "
                    "open-bell feed, so I can't confirm the current market status."
                )
            if is_quarterly_results_query(query):
                raise ResearchInputError(
                    "The connected NSE MCP catalogue does not currently provide "
                    "a company quarterly-results tool, so I can't retrieve those "
                    "figures. No unrelated index data was substituted."
                )
            raise ResearchInputError(
                "I couldn't match this question to a live NSE data tool. "
                "The dashboard can answer questions covered by the connected NSE "
                "market, equity, index, price, volume, valuation and corporate-action "
                "feeds; it won't invent data or substitute an unrelated report."
            )

        selected_symbols=list(dict.fromkeys(symbols or []))
        schema=tool.get("inputSchema") or {}
        required=schema.get("required") or []
        needs_company=any(
            ("symbol" in field.casefold() or "ticker" in field.casefold())
            and "filter" not in field.casefold()
            for field in required
        )
        if needs_company and not selected_symbols:
            search_term=_company_search_term(query)
            if search_term:
                matches=await lookup_symbols(search_term,conn,tools)
                normalized_term=re.sub(r"[^a-z0-9]+","",search_term.casefold())
                exact_matches=[
                    symbol for symbol in matches
                    if re.sub(r"[^a-z0-9]+","",symbol.casefold())==normalized_term
                ]
                if len(exact_matches)==1:
                    selected_symbols=exact_matches
                elif len(matches)==1:
                    selected_symbols=matches
                elif matches:
                    raise ResearchInputError(
                        "NSE found multiple possible companies for this question. "
                        "Use Search NSE and select the intended ticker."
                    )

        requested_indexes=requested_current_index_names(query)
        if tool["name"]=="cm_get_index_quote" and requested_indexes:
            index_rows=[]
            responses=[]
            for index_name in requested_indexes:
                index_arguments=build_nse_tool_arguments(
                    tool,
                    f"Current value of {index_name}",
                    selected_symbols,
                    period_days,
                )
                result=await conn.call_tool(
                    tool["server"],
                    tool["name"],
                    index_arguments,
                )
                if getattr(result,"isError",False):
                    raise RuntimeError(
                        f"NSE tool {tool['name']} returned an error: {result}"
                    )
                payload=_extract_dynamic_payload(result)
                if isinstance(payload,dict) and payload.get("error"):
                    raise RuntimeError(
                        f"NSE tool {tool['name']} failed: {payload['error']}"
                    )
                index=payload.get("index") if isinstance(payload,dict) else None
                if not isinstance(index,dict):
                    raise RuntimeError(
                        f"NSE tool {tool['name']} returned no index details "
                        f"for {index_name}."
                    )
                index_rows.append(index)
                responses.append(payload)
            data={"indices":index_rows}
            for field in ("nseTimestamp","updatedAt","group"):
                if field in responses[0]:
                    data[field]=responses[0][field]
            arguments={"indexNames":[row["indexName"] for row in index_rows]}
        else:
            arguments=build_nse_tool_arguments(
                tool,
                query,
                selected_symbols,
                period_days,
            )
            result=await conn.call_tool(tool["server"],tool["name"],arguments)
            if getattr(result,"isError",False):
                raise RuntimeError(f"NSE tool {tool['name']} returned an error: {result}")
            data=_extract_dynamic_payload(result)
            if isinstance(data,dict) and data.get("error"):
                raise RuntimeError(f"NSE tool {tool['name']} failed: {data['error']}")
            if (
                tool["name"]=="cm_get_index_quote"
                and isinstance(data,dict)
                and isinstance(data.get("index"),dict)
            ):
                normalized_data={
                    key:data[key]
                    for key in ("nseTimestamp","updatedAt","group")
                    if key in data
                }
                normalized_data["indices"]=[data["index"]]
                data=normalized_data

    data=_filter_dynamic_payload(query,tool,data)
    data=json.loads(json.dumps(data,default=str))
    market_status=(
        _market_status_summary(data)
        if is_market_status_query(query) and tool.get("name")=="cm_get_open_bell"
        else None
    )
    explanation=(
        market_status["explanation"]
        if market_status
        else _describe_dynamic_result(query,tool,data)
    )
    report={
        "report_type":"market_status" if market_status else "nse_tool_result",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "symbols":selected_symbols,
        "tool_used":{"server":tool["server"],"name":tool["name"]},
        "arguments":arguments,
        "data":data,
        "explanation":explanation,
        "disclaimer":DISCLAIMER,
    }
    if market_status:
        report.update({
            "status":market_status["status"],
            "as_of":market_status["as_of"],
            "checked_at":market_status["checked_at"],
            "live":market_status["live"],
        })
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"nse_data_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

async def run_selected_stock_quote(symbols):
    selected_symbols=list(dict.fromkeys(
        symbol.strip().upper()
        for symbol in symbols
        if symbol.strip()
    ))
    if not selected_symbols:
        raise ResearchInputError("Select at least one NSE stock to load its live quote.")

    quote_query="Show the latest live NSE stock quote"
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        if not tools:
            raise RuntimeError("No NSE MCP tools discovered. Check endpoint URLs/network and run Stage 2.")
        tool=select_nse_data_tool(quote_query,tools,selected_symbols)
        if tool is None:
            raise ResearchInputError(
                "No live stock-quote tool is available in the connected NSE MCP catalogue."
            )
        arguments=build_nse_tool_arguments(
            tool,
            quote_query,
            selected_symbols,
            1,
        )
        result=await conn.call_tool(tool["server"],tool["name"],arguments)
        if getattr(result,"isError",False):
            raise RuntimeError(f"NSE tool {tool['name']} returned an error: {result}")
        data=_extract_dynamic_payload(result)
        if isinstance(data,dict) and data.get("error"):
            raise RuntimeError(f"NSE tool {tool['name']} failed: {data['error']}")

    data=json.loads(json.dumps(data,default=str))
    report={
        "report_type":"selected_stock_quote",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":quote_query,
        "symbols":selected_symbols,
        "tool_used":{"server":tool["server"],"name":tool["name"]},
        "arguments":arguments,
        "data":data,
        "explanation":(
            f"Live NSE quote data for {', '.join(selected_symbols)}."
        ),
        "disclaimer":DISCLAIMER,
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"selected_quote_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

def _company_search_term(query):
    stop_words={
        "a","about","an","and","analyze","analyse","are","as","at","average",
        "bank","between","by","change","close","compare","comparison","company",
        "corporate","day","days","did","dividend","dividends","do","does","for","from",
        "give","has","have","high","history","historical","how","in","is","it",
        "its","last","latest","low","market","month","months","moving","of","on",
        "over","past","perform","performed","performance","please","price","quote","recent","return",
        "returns","show","share","shares","stock","stocks","the","today","to",
        "trend","volatile","volatility","volume","was","week","weeks","were",
        "what","when","where","which","who","why","with","year","years","yesterday",
    }
    words=re.findall(r"[a-z0-9]+",query.casefold())
    return " ".join(word for word in words if word not in stop_words and not word.isdigit())

def _extract_dynamic_payload(result):
    if isinstance(result,(dict,list,str,int,float,bool)) or result is None:
        return result
    structured=getattr(result,"structuredContent",None)
    if structured is not None:
        return structured
    text_blocks=[
        item.text for item in (getattr(result,"content",[]) or [])
        if isinstance(getattr(item,"text",None),str)
    ]
    if text_blocks:
        text="\n".join(text_blocks)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    if hasattr(result,"model_dump"):
        return result.model_dump()
    raise ValueError("NSE response contained no readable data.")

def _filter_dynamic_payload(query,tool,data):
    if tool.get("name")!="nse_get_market_movers" or not isinstance(data,dict):
        return data
    asks_gainers=bool(re.search(r"\b(?:gainers?|winners?|advancers?)\b",query,re.IGNORECASE))
    asks_losers=bool(re.search(r"\b(?:losers?|fallers?|decliners?)\b",query,re.IGNORECASE))
    if asks_gainers==asks_losers:
        return data
    requested_key="gainers" if asks_gainers else "losers"
    return {key:value for key,value in data.items() if key==requested_key or not isinstance(value,list)}

def _describe_dynamic_result(query,tool,data):
    if isinstance(data,str):
        explanation=data
    elif isinstance(data,list):
        explanation=f"NSE {tool['name']} returned {len(data)} record(s)."
    elif isinstance(data,dict):
        if tool.get("name")=="cm_get_index_quote":
            indices=data.get("indices")
            if isinstance(indices,list) and indices:
                values=", ".join(
                    f"{index['indexName']}: {index['last']}"
                    for index in indices
                    if index.get("indexName") and index.get("last") is not None
                )
                if values:
                    timestamp=data.get("nseTimestamp")
                    as_of=f" as of {timestamp}" if timestamp else ""
                    return f"Current NSE index values — {values}.{as_of}"
        row_groups=[
            (key,value) for key,value in data.items()
            if isinstance(value,list) and value and all(isinstance(row,dict) for row in value)
        ]
        if tool.get("name")=="nse_get_market_movers" and row_groups:
            grouped_counts={label:len(rows) for label,rows in row_groups}
            if (
                asks_for_both_market_directions(query)
                and "gainers" in grouped_counts
                and "losers" in grouped_counts
            ):
                explanation=(
                    f"NSE returned {grouped_counts['gainers']} gainers and "
                    f"{grouped_counts['losers']} losers for this question."
                )
            else:
                label,count=row_groups[0][0],len(row_groups[0][1])
                explanation=f"NSE returned {count} {label} for this question."
        else:
            keys=list(data)
            explanation=(
                f"NSE {tool['name']} returned data for this question. "
                f"Available fields: {', '.join(keys[:12]) or 'none'}."
            )
    else:
        explanation=f"NSE {tool['name']} returned: {data!s}"
    if re.search(r"\bwhy\b|\bcaus(?:e|ed|es|ing)\b",query,re.IGNORECASE):
        explanation+=(
            " NSE's returned market data describes observed conditions; it does "
            "not establish the cause of a price or market move."
        )
    return explanation

async def run_governance_research(query,symbols,period_days):
    end_date=date.today()
    start_date=end_date-timedelta(days=period_days)
    results=[]
    for symbol in symbols:
        result=await fetch_governance_announcements(symbol,start_date,end_date)
        results.append(result)
    disclosures=[
        disclosure
        for result in results
        for disclosure in result["disclosures"]
    ]
    disclosures.sort(key=lambda item:item["sort_date"],reverse=True)
    disclosures=disclosures[:50]
    for disclosure in disclosures:
        disclosure.pop("sort_date",None)
    total_matches=sum(result["matches_found"] for result in results)
    if total_matches:
        answer=(
            f"NSE returned {total_matches} announcement(s) matching governance-risk "
            f"search terms for {', '.join(symbols)} between {start_date:%d %b %Y} "
            f"and {end_date:%d %b %Y}. Review the linked filings; a keyword match "
            f"is not a finding of wrongdoing. Showing the latest {len(disclosures)}."
        )
    else:
        answer=(
            f"No NSE announcement in the selected {period_days}-day window matched "
            f"the governance-risk search terms for {', '.join(symbols)}. This does "
            "not establish that no governance issue exists."
        )
    report={
        "report_type":"governance_disclosures",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "symbols":symbols,
        "period_days":period_days,
        "date_range":{"from":start_date.isoformat(),"to":end_date.isoformat()},
        "source":"NSE Corporate Announcements",
        "source_url":"https://www.nseindia.com/companies-listing/corporate-filings-announcements",
        "announcements_checked":{
            symbol:result["announcements_checked"]
            for symbol,result in zip(symbols,results)
        },
        "matches_found":total_matches,
        "disclosures":disclosures,
        "explanation":answer,
        "disclaimer":(
            "This is a keyword search of NSE announcement titles, descriptions, "
            "and NSE-provided summaries, "
            "not a legal or regulatory finding. Review the original NSE filings. "
            "No keyword match does not prove that no issue exists."
        ),
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"governance_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

async def run_52_week_high_screen(query,symbols=None):
    threshold_pct=5.0
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        tool=next(
            (item for item in tools if item["name"]=="cm_get_equity_stocks"),
            None,
        )
        if tool is None:
            raise RuntimeError(
                "NSE's live equity feed is unavailable for 52-week screening. "
                "Run Stage 2 to inspect discovered tools."
            )

        payloads=[]
        if symbols:
            for symbol in dict.fromkeys(symbols):
                result=await conn.call_tool(
                    tool["server"],
                    tool["name"],
                    {"limit":500,"symbolFilter":symbol},
                )
                if getattr(result,"isError",False):
                    raise RuntimeError(
                        f"NSE live-equity request failed for {symbol}: {result}"
                    )
                payloads.append((symbol,normalize_live_equity_stocks(result)))
        else:
            result=await conn.call_tool(
                tool["server"],
                tool["name"],
                {"limit":500,"symbolFilter":""},
            )
            if getattr(result,"isError",False):
                raise RuntimeError(f"NSE live-equity request failed: {result}")
            payloads.append((None,normalize_live_equity_stocks(result)))

    equities=[]
    failures=[]
    incomplete_count=0
    update_times=[]
    for requested_symbol,payload in payloads:
        update_times.append(payload["updated_at"])
        incomplete_count+=payload["incomplete_count"]
        rows=payload["stocks"]
        if requested_symbol:
            rows=[row for row in rows if row["symbol"]==requested_symbol]
            if not rows:
                failures.append({
                    "symbol":requested_symbol,
                    "error":"NSE live-equity feed returned no matching symbol with 52-week data.",
                })
        equities.extend(rows)

    candidates=[]
    for stock in equities:
        distance_pct=(
            (stock["high_52_week"]-stock["last_price"])
            / stock["high_52_week"]
            * 100
        )
        if distance_pct<=threshold_pct:
            candidates.append({
                **stock,
                "distance_from_high_pct":round(distance_pct,2),
                "status":(
                    "At or above reported 52-week high"
                    if distance_pct<=0
                    else f"Within {threshold_pct:g}% of reported 52-week high"
                ),
            })
    candidates.sort(key=lambda stock:stock["distance_from_high_pct"])

    is_market_wide=not symbols
    universe=(
        "NSE live equity feed (up to 500 returned instruments)"
        if is_market_wide
        else "User-selected NSE symbols"
    )
    updated_at=max(update_times) if update_times else None
    if candidates:
        explanation=(
            f"{len(candidates)} of {len(equities)} scanned NSE equity instruments "
            f"were within {threshold_pct:g}% of, or above, their reported 52-week high."
        )
    else:
        explanation=(
            f"No scanned NSE equity instrument was within {threshold_pct:g}% of its "
            "reported 52-week high."
        )
    if is_market_wide:
        explanation+=(
            " NSE's live feed caps this response at 500 instruments, so this is not "
            "an exhaustive scan of every NSE listing."
        )
    if incomplete_count:
        explanation+=f" {incomplete_count} feed row(s) lacked usable price or 52-week-high data."
    if failures:
        explanation+=f" {len(failures)} requested symbol(s) could not be matched."

    report={
        "report_type":"near_52_week_high",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "as_of":updated_at,
        "threshold_pct":threshold_pct,
        "universe":universe,
        "universe_count":(
            len(set(symbols))
            if symbols
            else sum(payload["returned"] for _,payload in payloads)
        ),
        "scanned_count":len(equities),
        "incomplete_count":incomplete_count,
        "stocks":candidates,
        "failures":failures,
        "explanation":explanation,
        "source":"NSE cm_get_equity_stocks live feed",
        "disclaimer":(
            "The screen compares NSE's reported live price with its reported "
            "52-week high. A near-high reading is descriptive, not a forecast or "
            "investment recommendation. The market-wide feed returns at most 500 "
            "instruments and may include exchange-traded products."
        ),
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"52_week_high_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

async def run_unusual_volume_screen(query,symbols=None):
    baseline_days=30
    spike_threshold_pct=100
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        volume_tool=next(
            (tool for tool in tools if tool["name"]=="get_volume_analysis"),
            None,
        )
        if volume_tool is None:
            raise RuntimeError(
                "NSE's per-stock volume-analysis tool is unavailable. "
                "Run Stage 2 to inspect discovered tools."
            )

        top_stocks=[]
        top_date=None
        if not symbols:
            top_tool=next(
                (tool for tool in tools if tool["name"]=="get_top_by_volume"),
                None,
            )
            if top_tool is None:
                raise RuntimeError(
                    "NSE's market-wide top-volume tool is unavailable. "
                    "Run Stage 2 to inspect discovered tools."
                )
            top_result=await conn.call_tool(
                top_tool["server"],
                top_tool["name"],
                {"date":date.today().isoformat(),"n":50,"sortBy":"volume"},
            )
            if getattr(top_result,"isError",False):
                raise RuntimeError(f"NSE top-by-volume request failed: {top_result}")
            top_payload=normalize_top_by_volume(top_result)
            top_stocks=top_payload["stocks"]
            top_date=top_payload["date"]
            symbols=[stock["symbol"] for stock in top_stocks]

        semaphore=asyncio.Semaphore(5)

        async def analyze_symbol(symbol):
            async with semaphore:
                result=await conn.call_tool(
                    volume_tool["server"],
                    volume_tool["name"],
                    {"symbol":symbol,"days":baseline_days},
                )
                if getattr(result,"isError",False):
                    raise RuntimeError(f"NSE volume analysis failed for {symbol}: {result}")
                return normalize_volume_analysis(result,symbol)

        outcomes=await asyncio.gather(
            *(analyze_symbol(symbol) for symbol in symbols),
            return_exceptions=True,
        )

    top_by_symbol={stock["symbol"]:stock for stock in top_stocks}
    analyzed=[]
    failures=[]
    for symbol,outcome in zip(symbols,outcomes):
        if isinstance(outcome,asyncio.CancelledError):
            raise outcome
        if isinstance(outcome,Exception):
            failures.append({"symbol":symbol,"error":str(outcome)})
            continue
        if top_date and outcome["date"]!=top_date:
            failures.append({
                "symbol":symbol,
                "error":(
                    f"Volume history is for {outcome['date']}, not the top-volume "
                    f"feed date {top_date}; excluded from same-session results."
                ),
            })
            continue
        top_stock=top_by_symbol.get(symbol,{})
        analyzed.append({
            "symbol":symbol,
            "date":outcome["date"],
            "volume":outcome["last_volume"],
            "average_volume":outcome["average_volume"],
            "change_vs_average_pct":outcome["last_vs_average_pct"],
            "spike_days_in_30":outcome["volume_spike_days"],
            "price_change_pct":top_stock.get("price_change_pct"),
        })

    unusual_stocks=sorted(
        (
            stock for stock in analyzed
            if stock["change_vs_average_pct"]>spike_threshold_pct
        ),
        key=lambda stock:stock["change_vs_average_pct"],
        reverse=True,
    )
    analysis_dates={stock["date"] for stock in analyzed}
    as_of_date=(
        top_date
        or (next(iter(analysis_dates)) if len(analysis_dates)==1 else None)
    )
    universe=(
        "Top NSE stocks by traded volume"
        if top_date
        else "User-selected NSE symbols"
    )
    if unusual_stocks:
        explanation=(
            f"{len(unusual_stocks)} of {len(analyzed)} screened stocks had latest "
            f"volume more than 2x their {baseline_days}-trading-day average. "
            f"The market-wide scan is limited to the top {len(top_stocks)} NSE "
            f"stocks by traded volume for {top_date}; it is not a scan of every NSE listing."
        )
    else:
        explanation=(
            f"No screened stock had latest volume more than 2x its "
            f"{baseline_days}-trading-day average."
        )
        if top_date:
            explanation+=(
                f" The scan covered the top {len(top_stocks)} NSE stocks by traded "
                f"volume for {top_date}, not every NSE listing."
            )
    if failures:
        explanation+=f" {len(failures)} stock analysis(es) were excluded; see the failure list."
    if not top_date and len(analysis_dates)>1:
        explanation+=" Selected symbols have different latest data dates; see each row's date."
    report={
        "report_type":"unusual_volume",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "as_of_date":as_of_date,
        "universe":universe,
        "universe_count":len(symbols),
        "scanned_count":len(analyzed),
        "failed_count":len(failures),
        "baseline_days":baseline_days,
        "spike_threshold_pct":spike_threshold_pct,
        "stocks":unusual_stocks,
        "failures":failures,
        "explanation":explanation,
        "source":"NSE get_top_by_volume and get_volume_analysis tools",
        "disclaimer":(
            "This is a relative trading-volume screen, not evidence of a cause, "
            "and not a forecast or investment recommendation. The market-wide scan "
            "covers only NSE's 50 highest-volume stocks for the reported date."
        ),
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"unusual_volume_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

async def run_turnover_screen(query,start_date,end_date,symbols=None):
    if start_date>end_date:
        raise ResearchInputError("NSE has no turnover data for a future date range.")
    if (end_date-start_date).days>=31:
        raise ResearchInputError(
            "The NSE turnover screen supports a maximum 31-calendar-day window."
        )
    requested_dates=[]
    current=start_date
    while current<=end_date:
        if current.weekday()<5:
            requested_dates.append(current)
        current+=timedelta(days=1)
    if not requested_dates:
        raise ResearchInputError("The requested turnover period contains no weekdays.")

    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        turnover_tool=select_nse_data_tool(query,tools,symbols)
        if turnover_tool is None:
            raise RuntimeError(
                "No connected NSE tool matches this turnover question. "
                "Run Stage 2 to inspect the available tools."
            )
        schema=turnover_tool.get("inputSchema") or {}
        properties=schema.get("properties") or {}
        date_fields=[
            (name,spec) for name,spec in properties.items()
            if "date" in name.casefold()
        ]
        count_fields=[
            (name,spec) for name,spec in properties.items()
            if name.casefold().replace("_","") in {"n","limit","count","topn"}
        ]
        sort_fields=[
            (name,spec) for name,spec in properties.items()
            if "sort" in name.casefold()
        ]
        if not date_fields or not count_fields or not sort_fields:
            raise RuntimeError(
                f"The matched NSE tool {turnover_tool.get('name','(unnamed)')} "
                "does not expose the date, result-count, and sort inputs required "
                "for a turnover screen."
            )
        semaphore=asyncio.Semaphore(5)

        async def fetch_daily_turnover(requested_date):
            async with semaphore:
                arguments=build_nse_tool_arguments(
                    turnover_tool,
                    query,
                    symbols,
                    max(1,(end_date-start_date).days+1),
                )
                for name,_spec in date_fields:
                    arguments[name]=requested_date.isoformat()
                for name,spec in count_fields:
                    maximum=spec.get("maximum")
                    if maximum is None:
                        match=re.search(
                            r"\bmax(?:imum)?\s*[:=]?\s*(\d+)\b",
                            str(spec.get("description") or ""),
                            re.IGNORECASE,
                        )
                        maximum=int(match.group(1)) if match else 50
                    arguments[name]=max(
                        int(spec.get("minimum",1)),
                        min(50,int(maximum)),
                    )
                for name,spec in sort_fields:
                    enum=spec.get("enum") or []
                    value_option=next(
                        (
                            value for value in enum
                            if any(
                                term in str(value).casefold()
                                for term in ("turnover","value")
                            )
                        ),
                        None,
                    )
                    description=str(spec.get("description") or "").casefold()
                    if value_option is None and (
                        "turnover" in description or "value" in description
                    ):
                        value_option="value"
                    if value_option is None:
                        raise RuntimeError(
                            f"The matched NSE tool {turnover_tool.get('name','(unnamed)')} "
                            f"does not describe a traded-value option for {name}."
                        )
                    arguments[name]=value_option
                result=await conn.call_tool(
                    turnover_tool["server"],
                    turnover_tool["name"],
                    arguments,
                )
                if getattr(result,"isError",False):
                    raise RuntimeError(
                        f"NSE turnover request failed for {requested_date}: {result}"
                    )
                return normalize_top_by_turnover(result)

        outcomes=await asyncio.gather(
            *(fetch_daily_turnover(day) for day in requested_dates),
            return_exceptions=True,
        )

    requested_symbols=set(symbols or [])
    daily_dates=set()
    aggregates={}
    failures=[]
    incomplete_count=0
    for requested_date,outcome in zip(requested_dates,outcomes):
        if isinstance(outcome,asyncio.CancelledError):
            raise outcome
        if isinstance(outcome,Exception):
            failures.append({
                "requested_date":requested_date.isoformat(),
                "error":str(outcome),
            })
            continue
        actual_date=date.fromisoformat(outcome["date"])
        if actual_date<start_date or actual_date>end_date:
            failures.append({
                "requested_date":requested_date.isoformat(),
                "error":f"NSE returned out-of-range data dated {actual_date}.",
            })
            continue
        if actual_date in daily_dates:
            continue
        daily_dates.add(actual_date)
        incomplete_count+=outcome["incomplete_count"]
        for stock in outcome["stocks"]:
            symbol=stock["symbol"]
            if requested_symbols and symbol not in requested_symbols:
                continue
            aggregate=aggregates.setdefault(
                symbol,
                {
                    "symbol":symbol,
                    "observed_turnover_rupees":0.0,
                    "days_in_daily_top_50":0,
                    "first_seen":actual_date.isoformat(),
                    "last_seen":actual_date.isoformat(),
                },
            )
            aggregate["observed_turnover_rupees"]+=stock["traded_value"]
            aggregate["days_in_daily_top_50"]+=1
            aggregate["first_seen"]=min(aggregate["first_seen"],actual_date.isoformat())
            aggregate["last_seen"]=max(aggregate["last_seen"],actual_date.isoformat())

    stocks=sorted(
        aggregates.values(),
        key=lambda item:item["observed_turnover_rupees"],
        reverse=True,
    )[:5]
    for stock in stocks:
        stock["observed_turnover_rupees"]=round(
            stock["observed_turnover_rupees"],
            2,
        )
    if not daily_dates:
        raise RuntimeError(
            "NSE returned no usable daily turnover data for the requested period. "
            + (f"{len(failures)} date request(s) failed." if failures else "")
        )

    start_label=start_date.strftime("%d %b %Y")
    end_label=end_date.strftime("%d %b %Y")
    explanation=(
        f"Top {len(stocks)} stock(s) by observed traded value from "
        f"{len(daily_dates)} NSE trading date(s) between {start_label} and {end_label}."
    )
    if requested_symbols and not stocks:
        explanation=(
            "The selected symbol(s) did not appear in NSE's daily top-50-by-turnover "
            "results during this period, so their full-period turnover cannot be calculated."
        )
    explanation+=(
        " Daily traded value is summed only for rows returned in NSE's top 50 by "
        "value on each day. This is a limited screen, not an exhaustive monthly "
        "turnover total or ranking."
    )
    if failures:
        explanation+=f" {len(failures)} daily request(s) failed; see the failure list."
    if incomplete_count:
        explanation+=f" {incomplete_count} daily row(s) lacked usable turnover data."

    report={
        "report_type":"turnover_screen",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "date_range":{"from":start_date.isoformat(),"to":end_date.isoformat()},
        "as_of":max(daily_dates).isoformat(),
        "symbols":sorted(requested_symbols),
        "daily_top_n":50,
        "requested_weekdays":len(requested_dates),
        "trading_dates_covered":len(daily_dates),
        "unique_symbols_scanned":len(aggregates),
        "incomplete_count":incomplete_count,
        "stocks":stocks,
        "failures":failures,
        "explanation":explanation,
        "source":"NSE get_top_by_volume sorted by traded value",
        "disclaimer":(
            "This descriptive turnover screen uses only the top 50 returned "
            "instruments per trading date. For multi-day periods, it sums observed "
            "values only on dates each instrument appears; it is not a complete "
            "monthly turnover measure or an investment recommendation."
        ),
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"turnover_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

async def run_market_breadth(query):
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        breadth_tool=next(
            (tool for tool in tools if tool["name"]=="get_market_breadth"),
            None,
        )
        wrap_tool=next(
            (tool for tool in tools if tool["name"]=="cm_get_market_wrap"),
            None,
        )
        missing=[
            name
            for name,tool in (
                ("get_market_breadth",breadth_tool),
                ("cm_get_market_wrap",wrap_tool),
            )
            if tool is None
        ]
        if missing:
            raise RuntimeError(
                f"NSE market breadth and sentiment tools are unavailable: {', '.join(missing)}. "
                "Run Stage 2 to inspect discovered tools."
            )

        wrap_result=await conn.call_tool(
            wrap_tool["server"],
            wrap_tool["name"],
            {},
        )
        if getattr(wrap_result,"isError",False):
            raise RuntimeError(f"NSE market-wrap request failed: {wrap_result}")
        market_wrap=normalize_market_wrap(wrap_result)

        breadth_date=market_wrap["session_date"] or date.today().isoformat()
        breadth_result=await conn.call_tool(
            breadth_tool["server"],
            breadth_tool["name"],
            {"date":breadth_date},
        )
        if getattr(breadth_result,"isError",False):
            raise RuntimeError(f"NSE market-breadth request failed: {breadth_result}")
        breadth=normalize_market_breadth(breadth_result)

    ratio=breadth["ad_ratio"]
    if ratio is None:
        breadth_signal="Unavailable"
        signal_explanation="NSE did not return an advance/decline ratio."
    elif ratio<0.7:
        breadth_signal="Bearish breadth"
        signal_explanation=(
            f"The advance/decline ratio of {ratio:.2f} is below NSE's "
            "0.70 bearish-breadth threshold."
        )
    elif ratio>1.5:
        breadth_signal="Bullish breadth"
        signal_explanation=(
            f"The advance/decline ratio of {ratio:.2f} is above NSE's "
            "1.50 bullish-breadth threshold."
        )
    else:
        breadth_signal="Mixed breadth"
        signal_explanation=(
            f"The advance/decline ratio of {ratio:.2f} is between NSE's "
            "0.70 and 1.50 directional thresholds."
        )

    same_session=(
        market_wrap["session_date"]==breadth["date"]
        if market_wrap["session_date"]
        else None
    )
    explanation=(
        f"For {breadth['date']}, NSE recorded {breadth['advances']:,} advances, "
        f"{breadth['declines']:,} declines and {breadth['unchanged']:,} unchanged "
        f"stocks out of {breadth['total_stocks']:,}. {signal_explanation}"
    )
    if same_session:
        nifty=market_wrap["nifty50"]
        vix=market_wrap["india_vix"]
        if nifty and nifty["change_pct"] is not None:
            explanation+=f" Nifty 50 changed {nifty['change_pct']:+.2f}%."
        if vix and vix["last"] is not None:
            explanation+=f" India VIX was {vix['last']:.2f}"
            if vix["change_pct"] is not None:
                explanation+=f" ({vix['change_pct']:+.2f}% on the session)"
            explanation+="; VIX reflects expected volatility, not market direction."
    elif market_wrap["session_date"]:
        explanation+=(
            f" The market wrap is for {market_wrap['session_date']}, so its index "
            "and VIX figures are shown separately from the breadth date."
        )

    warnings=list(market_wrap["warnings"])
    if same_session is False:
        warnings.append(
            "NSE breadth and market-wrap data refer to different dates; interpret them separately."
        )
    elif same_session is None:
        warnings.append(
            "The market-wrap date could not be verified, so index and VIX context may refer to a different session."
        )
    if market_wrap["not_available"]:
        warnings.append(
            "NSE market wrap did not provide: "
            + ", ".join(market_wrap["not_available"])
            + "."
        )
    report={
        "report_type":"market_breadth",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "breadth":breadth,
        "breadth_signal":breadth_signal,
        "signal_explanation":signal_explanation,
        "market_wrap":market_wrap,
        "same_session":same_session,
        "explanation":explanation,
        "warnings":warnings,
        "source":"NSE get_market_breadth and live market wrap",
        "disclaimer":(
            "Breadth thresholds describe market participation for the reported date; "
            "they are not a forecast or investment recommendation. India VIX reflects "
            "expected volatility, not market direction."
        ),
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"market_breadth_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)

async def run_benchmark_screen(query,months,include_all=False):
    constituents=await fetch_nifty50_constituents()
    async with NSEConnection() as conn:
        tools=await conn.list_tools()
        tool=next((item for item in tools if item["name"]=="get_stock_vs_index"),None)
        if tool is None:
            raise RuntimeError("NSE stock-vs-index comparison is unavailable. Run Stage 2 to inspect discovered tools.")

        semaphore=asyncio.Semaphore(5)

        async def compare_constituent(constituent):
            async with semaphore:
                result=await conn.call_tool(
                    tool["server"],
                    tool["name"],
                    {
                        "symbol":constituent["symbol"],
                        "indexName":"Nifty 50",
                        "months":months,
                        "date":date.today().isoformat(),
                    },
                )
                if getattr(result,"isError",False):
                    raise RuntimeError(f"NSE comparison failed for {constituent['symbol']}: {result}")
                return normalize_stock_vs_index(
                    result,
                    constituent["symbol"],
                    constituent["company_name"],
                )

        outcomes=await asyncio.gather(
            *(compare_constituent(item) for item in constituents),
            return_exceptions=True,
        )

    comparisons=[]
    failures=[]
    for constituent,outcome in zip(constituents,outcomes):
        if isinstance(outcome,asyncio.CancelledError):
            raise outcome
        if isinstance(outcome,Exception):
            failures.append({
                "symbol":constituent["symbol"],
                "company_name":constituent["company_name"],
                "error":str(outcome),
            })
        else:
            comparisons.append(outcome)
    comparisons.sort(key=lambda item:item["outperformance_pct_points"],reverse=True)
    outperformers=[
        item for item in comparisons
        if item["outperformance_pct_points"]>0
    ]
    date_ranges={
        (item["base_date"],item["end_date"])
        for item in comparisons
    }
    benchmark_returns={
        item["nifty_return_pct"] for item in comparisons
    }
    common_dates=next(iter(date_ranges)) if len(date_ranges)==1 else None
    benchmark_return=next(iter(benchmark_returns)) if len(benchmark_returns)==1 else None
    if comparisons and include_all:
        explanation=(
            f"No individual company was specified. Showing {len(comparisons)} current "
            f"Nifty 50 constituents ranked by performance relative to the Nifty 50 "
            f"over {months} months."
        )
        if common_dates and benchmark_return is not None:
            explanation+=(
                f" The index returned {benchmark_return:+.2f}% from "
                f"{common_dates[0]} to {common_dates[1]}."
            )
    elif comparisons:
        explanation=(
            f"{len(outperformers)} of {len(comparisons)} current Nifty 50 constituents "
            f"outperformed the Nifty 50 over {months} months."
        )
        if common_dates and benchmark_return is not None:
            explanation+=(
                f" The index returned {benchmark_return:+.2f}% from "
                f"{common_dates[0]} to {common_dates[1]}."
            )
    else:
        explanation="NSE returned no usable stock-vs-index comparisons for the current Nifty 50 constituents."
    if failures:
        explanation+=f" {len(failures)} constituent comparison(s) failed; see the failure list."
    report={
        "report_type":"market_screen" if include_all else "benchmark_screen",
        "created_at":datetime.now().astimezone().isoformat(),
        "query":query,
        "universe":"Current Nifty 50 constituents",
        "universe_count":len(constituents),
        "scanned_count":len(comparisons),
        "failed_count":len(failures),
        "failures":failures,
        "benchmark":"Nifty 50",
        "period_months":months,
        "date_range":{
            "from":common_dates[0] if common_dates else None,
            "to":common_dates[1] if common_dates else None,
        },
        "nifty_return_pct":benchmark_return,
        "comparisons":comparisons,
        "outperformers":outperformers,
        "explanation":explanation,
        "source":"NSE Nifty 50 constituent file and NSE stock-vs-index MCP tool",
        "constituents_url":"https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
        "disclaimer":(
            "Returns are price-only and exclude dividends. NSE's comparison adjusts "
            "for splits and bonus issues; review any listed warnings for other "
            "corporate actions. This screens current constituents only, so it does "
            "not include former members and is not a prediction."
        ),
    }
    Path(REPORTS_DIR).mkdir(parents=True,exist_ok=True)
    path=Path(REPORTS_DIR)/f"benchmark_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report,{},None,str(path)
