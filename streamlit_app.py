import asyncio
import base64
import json
from pathlib import Path
from urllib.parse import quote
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
from src.research import lookup_nse_symbols,run_research,run_selected_stock_quote
from src.query_parser import parse_query
from src.settings import DISCLAIMER

QUICK_PROMPTS={
    "Today's breadth & sentiment":"Analyse today's market breadth and sentiment",
    "Nifty outperformers · 3 months":"Identify stocks outperforming Nifty in the last 3 months",
    "Unusual volume today":"Identify stocks witnessing unusual volume activity",
    "Near 52-week highs":"Find stocks approaching their 52-week high",
}

def use_quick_prompt():
    selected_prompt=st.session_state.get("quick_prompt")
    if selected_prompt:
        st.session_state["research_question"]=QUICK_PROMPTS[selected_prompt]

def on_selected_symbols_change():
    st.session_state.pop("result",None)
    st.session_state["selected_quote_pending"]=True

def clear_selected_symbols():
    st.session_state["selected_symbols"]=[]
    st.session_state["selected_quote_pending"]=False
    st.session_state.pop("result",None)

def show_stock_dataframe(rows,alt):
    frame=pd.json_normalize(rows)
    symbol_column=next(
        (
            column for column in frame.columns
            if str(column).casefold() in {
                "symbol","ticker","tradingsymbol","trading_symbol",
            }
        ),
        None,
    )
    column_config={}
    if symbol_column is not None:
        frame[symbol_column]=[
            (
                "https://www.nseindia.com/get-quotes/equity?symbol="
                f"{quote(str(symbol).strip().upper(),safe='')}"
            )
            if pd.notna(symbol) and str(symbol).strip()
            else None
            for symbol in frame[symbol_column]
        ]
        column_config[symbol_column]=st.column_config.LinkColumn(
            display_text=r"symbol=([^&]+)$",
            help="Open this stock's details on the official NSE website.",
        )
    st.dataframe(
        frame,
        column_config=column_config,
        hide_index=True,
        alt=alt,
    )

st.set_page_config(page_title="NSE Stock Research",layout="wide")
background_svg=Path(__file__).parent/"assets"/"nse_market_background.svg"
background_data=base64.b64encode(background_svg.read_bytes()).decode("ascii")
st.html(
    f"""
    <style>
    .stApp {{
        background-color: #F2E8D8;
        background-image:
            linear-gradient(rgba(242, 232, 216, 0.28), rgba(242, 232, 216, 0.36)),
            url("data:image/svg+xml;base64,{background_data}");
        background-attachment: fixed;
        background-position: center;
        background-repeat: no-repeat;
        background-size: cover;
    }}
    .st-key-nse_company_query input,
    .st-key-research_question textarea {{
        background-color: #F5EBDD !important;
        color: #342D2B !important;
        border-color: #B9947A !important;
    }}
    .st-key-nse_company_query input::placeholder,
    .st-key-research_question textarea::placeholder {{
        color: #6D574B !important;
        opacity: 1;
    }}
    .st-key-dashboard_header {{
        background-color: #FFFFFF;
        border: 1px solid #E6D8C5;
        border-radius: 12px;
        padding: 0.25rem 1rem;
    }}
    .st-key-dashboard_header h1 {{
        color: #4A2630 !important;
    }}
    .st-key-search_nse_button button:hover,
    .st-key-analyse_button button:hover {{
        background-color: #5F1D2B !important;
        color: #FFFFFF !important;
    }}
    </style>
    """
)
with st.container(key="dashboard_header"):
    st.title("NSE Stock Research Dashboard")
st.warning(DISCLAIMER)
st.pills(
    "Quick prompts",
    options=list(QUICK_PROMPTS),
    key="quick_prompt",
    on_change=use_quick_prompt,
)
if "nse_candidates" not in st.session_state:
    st.session_state.nse_candidates=[]
if "selected_symbols" not in st.session_state:
    st.session_state.selected_symbols=[]
if "selected_quote_pending" not in st.session_state:
    st.session_state.selected_quote_pending=False

with st.form("nse_company_search",border=False):
    search_query=st.text_input(
        "Search NSE companies",
        placeholder="Company name or ticker keyword, e.g. Asian Paints or HDFC",
        key="nse_company_query",
    )
    search_submitted=st.form_submit_button(
        "Search NSE",
        key="search_nse_button",
        type="primary",
    )
st.button(
    "Clear selected companies",
    key="clear_selected_companies",
    on_click=clear_selected_symbols,
)
if search_submitted:
    if not search_query.strip():
        st.error("Enter a company name or ticker keyword to search.")
    else:
        previous_selected=list(st.session_state.selected_symbols)
        with st.spinner("Searching NSE symbols..."):
            try:
                matches=asyncio.run(lookup_nse_symbols(search_query))
                st.session_state.nse_candidates=list(dict.fromkeys(
                    previous_selected+matches
                ))
                if len(matches)==1:
                    st.session_state.selected_symbols=list(dict.fromkeys(
                        previous_selected+matches
                    ))
                    st.session_state.selected_quote_pending=True
                    st.session_state.pop("result",None)
                if not matches:
                    st.info("No NSE symbols found. Try a shorter company name or ticker keyword.")
            except Exception as e:
                st.error(f"NSE symbol search failed: {e}")
if st.session_state.nse_candidates:
    st.caption(
        f"{len(st.session_state.nse_candidates)} NSE match(es). "
        "Company selection is optional for market-wide questions."
    )
    st.multiselect(
        "Companies to research",
        options=st.session_state.nse_candidates,
        key="selected_symbols",
        on_change=on_selected_symbols_change,
    )
if st.session_state.get("selected_quote_pending"):
    selected_symbols=st.session_state.selected_symbols
    st.session_state.selected_quote_pending=False
    if selected_symbols:
        with st.spinner(f"Loading live NSE quote for {', '.join(selected_symbols)}..."):
            try:
                st.session_state.result=asyncio.run(
                    run_selected_stock_quote(selected_symbols)
                )
            except Exception as e:
                st.session_state.pop("result",None)
                st.error(f"Could not load the selected stocks from NSE: {e}")

query=st.text_area(
    "Research question",
    key="research_question",
    placeholder=(
        "Ask about a company or the market, e.g. Which stocks outperformed Nifty "
        "over the last 3 months?"
    ),
    height=90,
)
st.caption(
    "Questions are matched against the connected NSE tools and their live input "
    "schemas. Company selection is optional when the ticker can be resolved; "
    "unsupported questions won't be replaced with an unrelated Nifty report."
)
days=st.slider("Lookback (calendar days)",30,1825,365,30)
if st.button("Analyse",type="primary",key="analyse_button"):
    selected_symbols=st.session_state.selected_symbols
    if not query.strip():
        if not selected_symbols:
            st.error("Enter a research question or select an NSE stock.")
            st.stop()
        st.session_state.pop("result",None)
        with st.spinner(f"Loading live NSE quote for {', '.join(selected_symbols)}..."):
            try:
                st.session_state.result=asyncio.run(
                    run_selected_stock_quote(selected_symbols)
                )
            except ValueError as e:
                st.error(str(e))
                st.stop()
            except Exception as e:
                st.error(f"Could not load the selected stocks from NSE: {e}")
                st.stop()
    else:
        st.session_state.pop("result",None)
        parsed_query=parse_query(query)
        if (
            parsed_query["benchmark_screen"]
            or parsed_query["market_breadth"]
            or parsed_query["market_performance"]
            or (parsed_query["near_52_week_high"] and not parsed_query["symbols"])
            or (parsed_query["unusual_volume"] and not parsed_query["symbols"])
        ):
            selected_symbols=[]
        elif parsed_query["governance"]:
            selected_symbols=parsed_query["symbols"] or selected_symbols
        spinner_text=(
            "Loading NSE market breadth and sentiment..."
            if parsed_query["market_breadth"]
            else "Screening NSE instruments near 52-week highs..."
            if parsed_query["near_52_week_high"]
            else "Checking NSE volume against recent averages..."
            if parsed_query["unusual_volume"]
            else "Scanning Nifty 50 stocks against the index..."
            if parsed_query["benchmark_screen"]
            else "Loading Nifty 50 performance..."
            if parsed_query["market_performance"]
            else "Searching NSE corporate announcements..."
            if parsed_query["governance"]
            else "Matching your question to live NSE data..."
        )
        with st.spinner(spinner_text):
            try: st.session_state.result=asyncio.run(run_research(query,selected_symbols or None,days))
            except ValueError as e:
                st.error(str(e))
                st.stop()
            except Exception as e:
                st.error(f"Research failed: {e}")
                st.info("Run `python -m src.stages.stage2_list_nse_tools` and inspect live tool schemas.")
                st.stop()
if "result" in st.session_state:
    report,frames,comparison,path=st.session_state.result
    if report.get("report_type")=="market_breadth":
        breadth=report["breadth"]
        market_wrap=report["market_wrap"]
        st.subheader("Market breadth and sentiment")
        st.info(report["explanation"])
        wrap_as_of=(
            market_wrap["nse_timestamp"]
            or market_wrap["date_label"]
            or "time unavailable"
        )
        wrap_status=(
            "End-of-day"
            if market_wrap["final"] is True
            else "Intraday or last published"
            if market_wrap["final"] is False
            else "Status unavailable"
        )
        st.caption(
            f"Breadth date: {breadth['date']} · NSE market-wrap snapshot: "
            f"{wrap_as_of} ({wrap_status})"
        )
        with st.container(horizontal=True):
            st.metric("Stocks covered",f"{breadth['total_stocks']:,}",border=True)
            st.metric("Advances",f"{breadth['advances']:,}",border=True)
            st.metric("Declines",f"{breadth['declines']:,}",border=True)
            st.metric("Unchanged",f"{breadth['unchanged']:,}",border=True)
            st.metric(
                "Advance/decline ratio",
                f"{breadth['ad_ratio']:.2f}"
                if breadth["ad_ratio"] is not None
                else "Unavailable",
                help="NSE describes ratios below 0.70 as bearish breadth and above 1.50 as bullish breadth.",
                border=True,
            )
        st.subheader(f"Breadth-based signal: {report['breadth_signal']}")
        st.write(report["signal_explanation"])
        with st.container(horizontal=True):
            nifty=market_wrap["nifty50"]
            if nifty:
                st.metric(
                    "Nifty 50",
                    f"{nifty['last']:,.2f}" if nifty["last"] is not None else "Unavailable",
                    f"{nifty['change_pct']:+.2f}%"
                    if nifty["change_pct"] is not None
                    else None,
                    delta_description="change for the market-wrap session",
                    help="NSE index value and daily percentage change.",
                    border=True,
                )
            india_vix=market_wrap["india_vix"]
            if india_vix:
                st.metric(
                    "India VIX",
                    f"{india_vix['last']:.2f}"
                    if india_vix["last"] is not None
                    else "Unavailable",
                    f"{india_vix['change_pct']:+.2f}%"
                    if india_vix["change_pct"] is not None
                    else None,
                    delta_description="change for the market-wrap session",
                    help="India VIX reflects expected volatility, not market direction.",
                    border=True,
                )

        breadth_table=pd.DataFrame(
            [
                {"Movement":"Advances","Stock count":breadth["advances"]},
                {"Movement":"Declines","Stock count":breadth["declines"]},
                {"Movement":"Unchanged","Stock count":breadth["unchanged"]},
            ]
        )
        display_mode=st.segmented_control(
            "Breadth display",
            ["Chart","Table"],
            default="Chart",
            key="market_breadth_display",
        )
        if display_mode=="Table":
            st.dataframe(
                breadth_table,
                hide_index=True,
                alt="NSE advances, declines, and unchanged stock counts",
            )
        else:
            st.echarts_chart(
                {
                    "tooltip":{"trigger":"axis"},
                    "dataset":{"source":breadth_table},
                    "xAxis":{"type":"category"},
                    "yAxis":{"type":"value","name":"Stocks"},
                    "series":[{
                        "type":"bar",
                        "encode":{
                            "x":"Movement",
                            "y":"Stock count",
                            "tooltip":["Movement","Stock count"],
                        },
                        "label":{"show":True,"position":"top"},
                    }],
                },
                alt=(
                    f"NSE market breadth on {breadth['date']}: "
                    f"{breadth['advances']} advances, {breadth['declines']} declines, "
                    f"{breadth['unchanged']} unchanged"
                ),
            )
        if market_wrap["mainboard"]:
            mainboard=market_wrap["mainboard"]
            st.caption(
                f"Mainboard EQ only: {mainboard['advances']} advances, "
                f"{mainboard['declines']} declines, {mainboard['unchanged']} unchanged."
            )
        for warning in report["warnings"]:
            st.warning(warning)
        st.caption(
            "Breadth signal uses NSE's published A/D ratio thresholds; it is descriptive, "
            "not a forecast or trading signal."
        )
        st.warning(report["disclaimer"])
    elif report.get("report_type")=="near_52_week_high":
        st.subheader("Stocks approaching 52-week highs")
        st.info(report["explanation"])
        st.caption(
            f"As of {report['as_of'] or 'time unavailable'} · "
            f"Threshold: within {report['threshold_pct']:g}% of, or above, "
            f"the reported 52-week high · Universe: {report['universe']}"
        )
        with st.container(horizontal=True):
            st.metric("Instruments screened",f"{report['scanned_count']}/{report['universe_count']}")
            st.metric("Near 52-week high",str(len(report["stocks"])))
        if report["stocks"]:
            rows=[
                {
                    "Symbol":stock["symbol"],
                    "Series":stock["series"],
                    "Last price":round(stock["last_price"],2),
                    "52-week high":round(stock["high_52_week"],2),
                    "Distance from high (%)":stock["distance_from_high_pct"],
                    "Status":stock["status"],
                }
                for stock in report["stocks"]
            ]
            show_stock_dataframe(
                rows,
                alt="NSE equity instruments within 5% of or above their reported 52-week high",
            )
        else:
            st.info("No instrument in the screened universe met the near-high threshold.")
        if report["failures"]:
            st.warning("Some requested symbols could not be matched by NSE.")
            show_stock_dataframe(
                report["failures"],
                alt="Requested NSE symbols that could not be matched",
            )
        st.warning(report["disclaimer"])
    elif report.get("report_type")=="unusual_volume":
        st.subheader("Unusual NSE trading volume")
        st.info(report["explanation"])
        st.caption(
            f"As of {report['as_of_date'] or 'date unavailable'} · "
            f"Universe: {report['universe']} · "
            f"Baseline: {report['baseline_days']} trading days · "
            "Unusual means more than 2x average volume."
        )
        with st.container(horizontal=True):
            st.metric("Stocks screened",f"{report['scanned_count']}/{report['universe_count']}")
            st.metric("Unusual-volume stocks",str(len(report["stocks"])))
        if report["stocks"]:
            rows=[
                {
                    "Symbol":stock["symbol"],
                    "Date":stock["date"],
                    "Latest volume":stock["volume"],
                    "30-day average volume":round(stock["average_volume"]),
                    "Above average (%)":round(stock["change_vs_average_pct"],2),
                    "Spike days in 30 sessions":stock["spike_days_in_30"],
                    "Price change (%)":stock["price_change_pct"],
                }
                for stock in report["stocks"]
            ]
            show_stock_dataframe(
                rows,
                alt="NSE stocks with latest trading volume more than twice their 30-session average",
            )
        else:
            st.info("No stocks in the screened universe crossed the unusual-volume threshold.")
        if report["failures"]:
            st.warning(
                f"{report['failed_count']} stock analysis(es) were excluded; "
                "the screen may be incomplete."
            )
            show_stock_dataframe(
                report["failures"],
                alt="NSE symbols excluded because volume data was unavailable or did not match the scan date",
            )
        st.warning(report["disclaimer"])
    elif report.get("report_type")=="turnover_screen":
        st.subheader("Top NSE stocks by observed turnover")
        st.info(report["explanation"])
        st.caption(
            f"Period: {report['date_range']['from']} to {report['date_range']['to']} · "
            f"Dates returned: {report['trading_dates_covered']} across "
            f"{report['requested_weekdays']} weekdays requested · "
            f"Daily universe: top {report['daily_top_n']} by traded value"
        )
        if report["stocks"]:
            rows=[
                {
                    "Symbol":stock["symbol"],
                    "Observed turnover (₹)":stock["observed_turnover_rupees"],
                    "Days in daily top 50":stock["days_in_daily_top_50"],
                    "First seen":stock["first_seen"],
                    "Last seen":stock["last_seen"],
                }
                for stock in report["stocks"]
            ]
            show_stock_dataframe(
                rows,
                alt="Five NSE stocks ranked by observed turnover in daily top-50 results",
            )
        else:
            st.info("No matching stocks appeared in the returned daily top-50 turnover data.")
        if report["failures"]:
            st.warning(
                f"{len(report['failures'])} daily request(s) failed; "
                "the turnover screen may be incomplete."
            )
            show_stock_dataframe(
                report["failures"],
                alt="NSE trading dates with unavailable turnover data",
            )
        st.warning(report["disclaimer"])
    elif report.get("report_type") in {"benchmark_screen","market_screen"}:
        market_screen=report["report_type"]=="market_screen"
        st.subheader(
            "Nifty 50 market-wide performance"
            if market_screen
            else "Stocks outperforming the Nifty 50"
        )
        st.info(report["explanation"])
        with st.container(horizontal=True):
            st.metric("Constituents scanned",f"{report['scanned_count']}/{report['universe_count']}")
            st.metric("Outperformers",str(len(report["outperformers"])))
            if report["nifty_return_pct"] is not None:
                st.metric("Nifty 50 return",f"{report['nifty_return_pct']:+.2f}%")
        st.caption(
            f"Universe: [Current Nifty 50 constituents]({report['constituents_url']}) · "
            f"Period: {report['period_months']} months · "
            f"Dates: {report['date_range']['from'] or 'unavailable'} to "
            f"{report['date_range']['to'] or 'unavailable'}"
        )
        displayed_comparisons=(
            report["comparisons"] if market_screen else report["outperformers"]
        )
        if displayed_comparisons:
            rows=[
                {
                    "Company":item["company_name"],
                    "Symbol":item["symbol"],
                    "Stock return (%)":round(item["stock_return_pct"],2),
                    "Nifty 50 return (%)":round(item["nifty_return_pct"],2),
                    "Outperformance (pp)":round(item["outperformance_pct_points"],2),
                    "Warnings":"; ".join(item["warnings"]),
                }
                for item in displayed_comparisons
            ]
            show_stock_dataframe(
                rows,
                alt=(
                    "Current Nifty 50 constituents ranked by return relative to the index"
                    if market_screen
                    else "Nifty 50 constituent stocks with returns above the Nifty 50 benchmark"
                ),
            )
        else:
            st.info(
                "No comparable Nifty 50 data was returned for this period."
                if market_screen
                else "No Nifty 50 constituent outperformed the index in this period."
            )
        if report["failures"]:
            st.warning(
                f"{report['failed_count']} constituent comparison(s) failed; "
                "the screen may be incomplete."
            )
            show_stock_dataframe(
                report["failures"],
                alt="Nifty 50 constituents whose comparison data could not be retrieved",
            )
        st.warning(report["disclaimer"])
    elif report.get("report_type")=="governance_disclosures":
        st.subheader("NSE governance-related disclosures")
        st.info(report["explanation"])
        st.caption(
            f"Source: [NSE Corporate Announcements]({report['source_url']}) · "
            f"Coverage: {report['date_range']['from']} to {report['date_range']['to']}"
        )
        for index,disclosure in enumerate(report["disclosures"]):
            with st.container(border=True):
                st.markdown(
                    f"**{disclosure['company_name']} ({disclosure['symbol']}) · "
                    f"{disclosure['date']} · {disclosure['category']}**"
                )
                st.write(disclosure["summary"])
                st.caption(
                    f"{disclosure['summary_source']} · Matched terms: "
                    f"{', '.join(disclosure['matched_terms'])}"
                )
                if disclosure["filing_url"]:
                    st.link_button(
                        "Open original NSE filing",
                        disclosure["filing_url"],
                        key=f"nse_filing_{index}",
                    )
        st.warning(report["disclaimer"])
    elif report.get("report_type")=="investment_advice_boundary":
        st.subheader("Factual NSE research")
        st.info(report["explanation"])
        st.markdown("You can ask for:")
        for alternative in report["alternatives"]:
            st.markdown(f"- {alternative}")
        st.warning(report["disclaimer"])
    elif report.get("report_type")=="market_status":
        st.subheader("NSE market status")
        st.metric("Trading session",report["status"])
        st.info(report["explanation"])
        st.caption(
            f"Source: NSE market · Tool: {report['tool_used']['name']} · "
            f"Checked: {report['checked_at']}"
        )
        st.warning(report["disclaimer"])
    elif report.get("report_type") in {"nse_tool_result","selected_stock_quote"}:
        selected_quote=report.get("report_type")=="selected_stock_quote"
        st.subheader(
            "Live NSE quote for selected stocks"
            if selected_quote
            else "NSE data response"
        )
        st.info(report["explanation"])
        tool=report["tool_used"]
        st.caption(
            f"Source: NSE {tool['server']} · Tool: {tool['name']} · "
            f"Arguments: {json.dumps(report['arguments'],ensure_ascii=False)}"
        )
        data=report["data"]
        row_groups=[]
        metadata={}
        if isinstance(data,list) and data and all(isinstance(row,dict) for row in data):
            row_groups=[("NSE results",data)]
        elif isinstance(data,dict):
            row_groups=[
                (key,value) for key,value in data.items()
                if isinstance(value,list) and value and all(isinstance(row,dict) for row in value)
            ]
            metadata={key:value for key,value in data.items() if key not in {name for name,_ in row_groups}}
            if selected_quote:
                metadata.pop("count",None)
        if row_groups:
            for name,rows in row_groups:
                st.subheader(name.replace("_"," ").capitalize())
                show_stock_dataframe(
                    rows,
                    alt=f"{name.replace('_',' ')} returned by the NSE {tool['name']} tool",
                )
            if metadata and tool["name"]!="cm_get_index_quote":
                with st.expander("Other NSE response details"):
                    st.json(metadata)
        else:
            st.json(data)
        st.warning(report["disclaimer"])
    else:
        st.subheader("Computed metrics")
        for warning in report.get("warnings",[]):
            st.warning(warning)
        cols=st.columns(len(report["metrics"]))
        for col,(symbol,m) in zip(cols,report["metrics"].items()):
            with col:
                st.markdown(f"**{symbol}**"); st.metric("Latest close",f"{m['latest_close']:,.2f}")
                st.metric("Cumulative return",f"{m['cumulative_return_pct']:+.2f}%")
                st.write(f"SMA20: {m['latest_sma20']:,.2f}"); st.write(f"SMA50: {m['latest_sma50']:,.2f}")
                v=m["volume_change_pct"]; st.write("Volume trend: "+(f"{v:+.2f}% vs prior window" if v is not None else "Insufficient volume history"))
        for sym,df in frames.items():
            st.subheader(f"{sym}: close and moving averages")
            fig=go.Figure()
            for col in ["close","sma20","sma50"]: fig.add_trace(go.Scatter(x=df.date,y=df[col],name=col.upper()))
            fig.update_layout(height=400,hovermode="x unified",yaxis_title="Price")
            st.plotly_chart(fig,width="stretch",alt=f"{sym} closing prices with 20- and 50-session moving averages")
            vf=go.Figure()
            vf.add_trace(go.Bar(x=df.date,y=df.volume,name="Volume"))
            vf.add_trace(go.Scatter(x=df.date,y=df.volume_sma20,name="20-session average volume"))
            vf.update_layout(height=300,hovermode="x unified",yaxis_title="Volume")
            st.plotly_chart(vf,width="stretch",alt=f"{sym} daily trading volume and 20-session average volume")
        if comparison is not None:
            st.subheader("Normalized comparison (first close = 100)")
            cf=go.Figure()
            for sym in comparison.columns: cf.add_trace(go.Scatter(x=comparison.index,y=comparison[sym],name=sym))
            cf.update_layout(height=400,hovermode="x unified",yaxis_title="Indexed performance")
            st.plotly_chart(cf,width="stretch",alt="Normalized historical share-price performance comparison")
            st.json(report["comparison"])
        st.subheader("AI-assisted explanation"); st.write(report["explanation"])
    st.caption(f"Saved locally: {path}")
    st.download_button(
        "Download report JSON",
        json.dumps(report,indent=2),
        file_name=path.replace("\\","/").rsplit("/",1)[-1],
        mime="application/json",
    )
