import json
import re
from datetime import date, timedelta
from openai import OpenAI
from .settings import OPENAI_API_KEY,OPENAI_MODEL

def select_tool_with_llm(query,symbol,tools):
    if not OPENAI_API_KEY: return None
    compact=[{"server":t["server"],"name":t["name"],"description":t["description"],"inputSchema":t["inputSchema"]} for t in tools]
    r=OpenAI(api_key=OPENAI_API_KEY).chat.completions.create(
      model=OPENAI_MODEL,temperature=0,response_format={"type":"json_object"},
      messages=[{"role":"system","content":'Select one historical daily equity price/volume MCP tool. Return JSON {"server":"...","tool_name":"...","arguments":{}} conforming to its schema. Never invent a tool. If none fits, return empty strings.'},
                {"role":"user","content":json.dumps({"question":query,"symbol":symbol,"tools":compact})}])
    try:
        x=json.loads(r.choices[0].message.content or "{}")
        return {"server":x.get("server"),"tool_name":x.get("tool_name"),"arguments":x.get("arguments") or {}}
    except Exception: return None

_TOOL_STOP_WORDS={
    "a","about","an","and","are","as","at","be","by","can","did","do","does",
    "for","from","give","how","i","in","is","it","me","my","of","on","or",
    "please","show","tell","the","their","them","there","these","this","to",
    "today","tomorrow","what","when","where","which","who","why","with","yesterday",
}
_TOOL_GENERIC_WORDS={
    "current","equity","index","latest","live","market","nse","recent","share",
    "result","results","shares","stock","stocks",
}
_TOOL_SYNONYMS={
    "advances":"breadth","declines":"breadth","advance":"breadth","decline":"breadth",
    "mood":"sentiment","vix":"sentiment","risk":"volatility",
    "volatile":"volatility","fluctuation":"volatility","fluctuations":"volatility",
    "dividend":"corporate","dividends":"corporate","bonus":"corporate","split":"corporate",
    "buyback":"corporate","buybacks":"corporate","rights":"corporate",
    "pe":"valuation","pb":"valuation","yield":"valuation",
    "quote":"price","quotes":"price","ltp":"price","close":"price","closing":"price",
    "move":"movement","moved":"movement","moves":"movement",
    "return":"performance","returns":"performance","trend":"performance",
    "gainer":"gainers","gaining":"gainers","loser":"losers","losing":"losers",
    "highest":"top","largest":"top","greatest":"top","most":"top",
    "traded":"volume","quantity":"volume",
}
_QUARTERLY_RESULTS_PATTERN=re.compile(
    r"\b(?:q[1-4]|quarter(?:ly)?\s+results?|earnings?|financial\s+results?)\b",
    re.IGNORECASE,
)
_MARKET_STATUS_PATTERN=re.compile(
    r"\b(?:nse|market|exchange|trading(?:\s+session)?)\b.{0,40}"
    r"\b(?:open|closed)\b",
    re.IGNORECASE,
)
_NON_RESEARCH_TOOLS={
    "force_gc","get_cache_status","cm_get_data_status","cm_get_allstocks_status",
    "nse_lookup_symbol","search_symbols",
}
_INDEX_ONLY_TOOLS={
    "compare_indices","get_index_history","get_index_movers","get_index_performance",
    "get_index_snapshot","get_index_valuation","cm_get_index_quote",
}
_INDEX_NAMES=(
    "Nifty Smallcap 100","Nifty Midcap 100","Nifty Next 50","Nifty 500",
    "Nifty Bank","Nifty IT","Nifty 50","India VIX",
)

def _tool_tokens(value):
    normalized=re.sub(r"\bp\s*/\s*e\b"," pe ",str(value or "").casefold())
    normalized=re.sub(r"\bp\s*/\s*b\b"," pb ",normalized)
    normalized=re.sub(r"\bq[1-4]\b"," quarterly ",normalized)
    tokens=re.findall(r"[a-z]+|\d+",normalized)
    return {
        _TOOL_SYNONYMS.get(token,token)
        for token in tokens
        if token not in _TOOL_STOP_WORDS and len(token)>1
    }

def is_quarterly_results_query(query):
    return bool(_QUARTERLY_RESULTS_PATTERN.search(query))

def is_market_status_query(query):
    return bool(_MARKET_STATUS_PATTERN.search(query))

def asks_for_both_market_directions(query):
    asks_gainers=bool(
        re.search(r"\b(?:gainers?|winners?|advancers?)\b",query,re.IGNORECASE)
    )
    asks_losers=bool(
        re.search(r"\b(?:losers?|fallers?|decliners?)\b",query,re.IGNORECASE)
    )
    asks_either=bool(re.search(r"\bor\b",query,re.IGNORECASE))
    return asks_gainers and asks_losers and not asks_either

def _requested_market_direction(query):
    asks_gainers=bool(
        re.search(r"\b(?:gainers?|winners?|advancers?)\b",query,re.IGNORECASE)
    )
    asks_losers=bool(
        re.search(r"\b(?:losers?|fallers?|decliners?)\b",query,re.IGNORECASE)
    )
    if asks_gainers==asks_losers:
        return None
    return "gain" if asks_gainers else "loss"

def _direction_value_matches(value,direction):
    normalized=re.sub(r"[^a-z]","",str(value).casefold())
    aliases={
        "gain":{
            "gain","gainer","gainers","gaining","winner","winners",
            "advancer","advancers","up",
        },
        "loss":{
            "loss","loser","losers","looser","loosers","losing","faller",
            "fallers","decliner","decliners","down",
        },
    }
    return normalized in aliases[direction]

def select_nse_data_tool(query,tools,symbols=None):
    query_tokens=_tool_tokens(query)-_TOOL_GENERIC_WORDS
    query_tokens-={
        token.casefold()
        for symbol in (symbols or [])
        for token in re.findall(r"[a-z]+|\d+",symbol.casefold())
    }
    requested_indexes=requested_current_index_names(query)
    if requested_indexes:
        index_quote_tool=next(
            (tool for tool in tools if tool.get("name")=="cm_get_index_quote"),
            None,
        )
        if index_quote_tool:
            return index_quote_tool
    asks_for_both_directions=asks_for_both_market_directions(query)
    if asks_for_both_directions:
        primary_combined_tool=next(
            (
                tool for tool in tools
                if "primary tool" in (
                    f"{tool.get('name','')} {tool.get('description','')}"
                ).casefold()
                and {"gainers","losers"} <= _tool_tokens(
                    f"{tool.get('name','')} {tool.get('description','')}"
                )
                and "direction" not in (
                    (tool.get("inputSchema") or {}).get("required") or []
                )
            ),
            None,
        )
        if primary_combined_tool:
            return primary_combined_tool
    if is_market_status_query(query):
        return next(
            (tool for tool in tools if tool.get("name")=="cm_get_open_bell"),
            None,
        )
    if not query_tokens:
        return None

    asks_about_stocks=bool(re.search(
        r"\b(?:stock|stocks|share|shares|company|companies|equity|equities)\b",
        query,
        re.IGNORECASE,
    ))
    asks_for_yield=bool(re.search(r"\byield\b",query,re.IGNORECASE))
    asks_for_stock_valuation=(
        asks_about_stocks
        and "valuation" in query_tokens
    )
    if asks_for_stock_valuation or (asks_about_stocks and asks_for_yield):
        return None
    if (
        re.search(r"\b(?:why|cause|caused|happened)\b",query,re.IGNORECASE)
        and re.search(r"\b(?:market|nifty|indices|index)\b",query,re.IGNORECASE)
    ):
        for preferred_name in ("cm_get_closing_bell","cm_get_market_wrap","get_market_mood"):
            preferred=next(
                (tool for tool in tools if tool.get("name")==preferred_name),
                None,
            )
            if preferred:
                return preferred
    asks_for_latest_price=(
        bool(re.search(r"\b(?:latest|current|live|now)\b",query,re.IGNORECASE))
        and bool(query_tokens & {"price"})
    )
    asks_for_price=bool(query_tokens & {"price"})
    asks_for_dated_price=(
        bool(re.search(r"\b(?:on|for)\s+\d{4}-\d{2}-\d{2}\b|\byesterday\b",query,re.IGNORECASE))
        and bool(query_tokens & {"price"})
    )
    ranked=[]
    for tool in tools:
        name=tool.get("name","")
        if name in _NON_RESEARCH_TOOLS:
            continue
        if name in {"get_cache_status","cm_get_data_status","cm_get_allstocks_status"}:
            continue
        if asks_about_stocks and name in _INDEX_ONLY_TOOLS:
            continue
        if asks_for_yield and name=="get_corporate_actions":
            continue
        searchable=f"{name.replace('_',' ')} {tool.get('description','')}"
        name_tokens=_tool_tokens(name.replace("_"," "))
        description_tokens=_tool_tokens(tool.get("description",""))
        schema=tool.get("inputSchema") or {}
        if (
            asks_for_both_directions
            and "direction" in (schema.get("required") or [])
        ):
            continue
        schema_parts=[]
        for field,spec in (schema.get("properties") or {}).items():
            schema_parts.append(field.replace("_"," "))
            schema_parts.append(str(spec.get("description") or ""))
            schema_parts.extend(str(value) for value in (spec.get("enum") or []))
        schema_tokens=_tool_tokens(" ".join(schema_parts))
        matched_name=query_tokens & name_tokens
        matched_description=query_tokens & description_tokens
        matched_schema=query_tokens & schema_tokens
        score=(
            (len(matched_name)*3)
            + (len(matched_description)-len(matched_name))
            + (len(matched_schema)*2)
        )
        normalized_search=searchable.casefold()
        for phrase in ("top gainers","top losers","market movers","market breadth",
                       "corporate actions","stock history","index performance",
                       "market mood","market wrap","closing bell","open bell"):
            if phrase in normalized_search and all(
                token in query_tokens for token in _tool_tokens(phrase)
            ):
                score+=3
        if (
            "primary tool" in searchable.casefold()
            and query_tokens & {"gainers","losers","movers"}
        ):
            score+=4
        if asks_for_latest_price and name in {"cm_get_stock_quote","get_bulk_quote"}:
            score+=5
        elif (
            asks_for_price
            and not query_tokens & {"history","historical","performance"}
            and name in {"cm_get_stock_quote","get_bulk_quote"}
        ):
            score+=5
        if asks_for_dated_price and name=="get_ltp_by_date":
            score+=5
        if score:
            ranked.append((score,tool))

    if not ranked:
        return None
    ranked.sort(key=lambda item:(item[0],item[1].get("name","")),reverse=True)
    return ranked[0][1] if ranked[0][0]>=1 else None

def _query_index_names(query):
    normalized=" ".join(re.findall(r"[a-z0-9]+",query.casefold()))
    matches=[]
    for index_name in _INDEX_NAMES:
        aliases=(index_name,)
        if index_name=="Nifty Bank":
            aliases+=(
                "Bank Nifty","NiftyBank","BankNifty","Bank 50","Bank50",
            )
        for alias in aliases:
            normalized_name=" ".join(re.findall(r"[a-z0-9]+",alias.casefold()))
            match=re.search(
                rf"(?<![a-z0-9]){re.escape(normalized_name)}(?![a-z0-9])",
                normalized,
            )
            if match:
                matches.append((match.start(),index_name))
                break
    ordered=[]
    for _,index_name in sorted(matches):
        if index_name not in ordered:
            ordered.append(index_name)
    return ordered

def requested_current_index_names(query):
    if not re.search(
        r"\b(?:current|latest|live|now|values?|quotes?|levels?)\b",
        query,
        re.IGNORECASE,
    ):
        return []
    index_names=_query_index_names(query)
    return index_names if len(index_names)>1 else []

def _bounded_integer(value,spec):
    minimum=spec.get("minimum",1)
    maximum=spec.get("maximum")
    result=max(minimum,value)
    if maximum is not None:
        result=min(maximum,result)
    return int(result)

def _query_duration(query):
    match=re.search(r"\b(\d+)\s*(day|week|month|year)s?\b",query.casefold())
    if match:
        return int(match.group(1)),match.group(2)
    match=re.search(r"\b(?:last|past|previous)\s+(day|week|month|year)\b",query.casefold())
    if match:
        return 1,match.group(1)
    return None

def build_nse_tool_arguments(tool,query,symbols=None,period_days=365):
    schema=tool.get("inputSchema") or {}
    properties=schema.get("properties") or {}
    required=set(schema.get("required") or [])
    symbols=list(dict.fromkeys(symbols or []))
    today=date.today()
    lowered=query.casefold()
    date_value=today-timedelta(days=1) if "yesterday" in lowered else today
    indexes=_query_index_names(query)
    arguments={}

    for name,spec in properties.items():
        lowered_name=name.casefold()
        field_type=spec.get("type")
        if "symbol" in lowered_name or "ticker" in lowered_name:
            if "filter" in lowered_name:
                arguments[name]=symbols[0] if symbols else ""
            elif field_type=="array":
                if symbols:
                    arguments[name]=symbols[:int(spec.get("maxItems",50))]
            elif symbols:
                arguments[name]=symbols[0]
        elif lowered_name in {"indexnames","indices"} and field_type=="array":
            chosen=indexes or ["Nifty 50","Nifty Bank"]
            if tool.get("name")=="compare_indices" and len(chosen)<2:
                alternative=next(
                    (name for name in ("Nifty 50","Nifty Bank") if name not in chosen),
                    None,
                )
                if alternative:
                    chosen.append(alternative)
            arguments[name]=chosen[:int(spec.get("maxItems",10))]
        elif "indexname" in lowered_name:
            index_name=(
                indexes[0]
                if indexes
                else ""
                if tool.get("name")=="nse_get_market_movers"
                else "Nifty 50"
            )
            if tool.get("name")=="cm_get_index_quote":
                index_name={
                    "Nifty Bank":"NIFTY BANK",
                    "Nifty Smallcap 100":"NIFTY SMLCAP 100",
                }.get(index_name,index_name.upper())
            if tool.get("name")=="nse_get_market_movers" and index_name:
                supported={
                    "Nifty 50":"NIFTY",
                    "Nifty Bank":"BANKNIFTY",
                    "Nifty Next 50":"NIFTYNEXT50",
                }
                if index_name not in supported:
                    raise ValueError(
                        f"NSE market movers does not support the {index_name} filter."
                    )
                index_name=supported[index_name]
            arguments[name]=index_name
        elif lowered_name=="index" and field_type=="string":
            arguments[name]="loosers" if "loser" in lowered else "gainers"
        elif lowered_name=="direction":
            requested_direction=_requested_market_direction(query)
            if requested_direction:
                enum_values=spec.get("enum") or []
                direction_value=next(
                    (
                        value for value in enum_values
                        if _direction_value_matches(value,requested_direction)
                    ),
                    None,
                )
                description=str(spec.get("description") or "")
                if direction_value is None:
                    quoted_values=re.findall(r"""['"]([^'"]+)['"]""",description)
                    direction_value=next(
                        (
                            value for value in quoted_values
                            if _direction_value_matches(value,requested_direction)
                        ),
                        None,
                    )
                if direction_value is None:
                    lowered_description=description.casefold()
                    if (
                        re.search(r"\bgain\b",lowered_description)
                        and re.search(r"\bloss\b",lowered_description)
                    ):
                        direction_value=requested_direction
                    else:
                        direction_value=(
                            "gainers" if requested_direction=="gain" else "losers"
                        )
                arguments[name]=direction_value
        elif "from" in lowered_name or "start" in lowered_name:
            arguments[name]=(today-timedelta(days=period_days)).isoformat()
        elif "to" in lowered_name or "end" in lowered_name or lowered_name=="date":
            arguments[name]=date_value.isoformat()
        elif "months" in lowered_name:
            amount=_query_duration(lowered)
            months=round(period_days/30)
            if amount:
                number,unit=amount
                months=max(1,round(number/30)) if unit=="day" else (
                    max(1,round(number*7/30)) if unit=="week" else
                    number*12 if unit=="year" else number
                )
            arguments[name]=_bounded_integer(months,spec)
        elif "days" in lowered_name:
            amount=_query_duration(lowered)
            if amount:
                number,unit=amount
                sessions=round(number*5/7) if unit=="day" else (
                    number*5 if unit=="week" else
                    number*21 if unit=="month" else number*252
                )
            else:
                sessions=round(period_days*5/7)
            arguments[name]=_bounded_integer(sessions,spec)
        elif lowered_name.replace("_","") in {"limit","n","count","topn"}:
            requested=re.search(r"\b(?:top|first|show)\s+(\d+)\b",lowered)
            arguments[name]=_bounded_integer(
                int(requested.group(1))
                if requested
                else 100
                if tool.get("name")=="cm_get_equity_stocks"
                else 10,
                spec,
            )
        elif lowered_name=="period":
            period_match=_query_duration(lowered)
            if period_match:
                amount,unit=period_match
                value=f"{amount}{'D' if unit=='day' else 'W' if unit=='week' else 'M' if unit=='month' else 'Y'}"
            else:
                value="1D"
            enum=spec.get("enum")
            arguments[name]=value if not enum or value in enum else enum[0]
        elif lowered_name=="scope":
            enum=spec.get("enum") or []
            arguments[name]="equity" if not enum or "equity" in enum else enum[0]
        elif lowered_name.replace("_","")=="sortby":
            arguments[name]="value" if re.search(
                r"\b(?:turnover|traded\s+value|value\s+traded)\b",
                lowered,
            ) else "volume"
        elif lowered_name=="filter" and field_type=="string":
            arguments[name]=indexes[0] if indexes else ""
        elif lowered_name=="query":
            arguments[name]=query
        elif field_type=="boolean":
            arguments[name]=False
        elif field_type=="string" and spec.get("enum"):
            arguments[name]=spec["enum"][0]

    missing=required-arguments.keys()
    if missing:
        if missing=={"direction"}:
            raise ValueError(
                "Specify whether you want top NSE gainers or top NSE losers."
            )
        raise ValueError(
            f"Cannot determine required NSE tool input(s) {sorted(missing)} for "
            f"{tool.get('name','selected tool')}. Search for and select the company "
            "or narrow the question to the requested NSE data."
        )
    if tool.get("name")=="compare_stocks" and len(arguments.get("symbols",[]))<2:
        raise ValueError("NSE stock comparison requires at least two selected symbols.")
    return arguments

def factual_explanation(metrics,comparison=None):
    lines=[]
    for s,m in metrics.items():
        lines.append(f"{s}: close moved from {m['first_close']} to {m['latest_close']} between {m['start_date']} and {m['end_date']} ({m['cumulative_return_pct']:+.2f}% cumulative). Latest SMA20 {m['latest_sma20']}; SMA50 {m['latest_sma50']}. Latest 20-session average volume {m['recent_20_session_avg_volume']}.")
    if comparison: lines.append("Comparison rebases each stock's first available close to 100; it compares percentage movement, not share-price levels.")
    lines.append("Historical performance does not predict future returns. This is not an investment recommendation.")
    return "\n\n".join(lines)

def explain_with_llm(query,metrics,comparison=None):
    if not OPENAI_API_KEY: return factual_explanation(metrics,comparison)
    r=OpenAI(api_key=OPENAI_API_KEY).chat.completions.create(
      model=OPENAI_MODEL,temperature=0.2,
      messages=[{"role":"system","content":"Write a concise educational summary using ONLY numeric facts in computed_metrics/comparison. Do not calculate, estimate, recommend, give targets, or claim causes. Say historical performance does not predict future returns."},
                {"role":"user","content":json.dumps({"query":query,"computed_metrics":metrics,"comparison":comparison or {}})}])
    return r.choices[0].message.content or factual_explanation(metrics,comparison)
