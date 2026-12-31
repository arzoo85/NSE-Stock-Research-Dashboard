import pandas as pd
def calculate_metrics(df):
    d=df.copy().sort_values("date").reset_index(drop=True)
    d["sma20"]=d.close.rolling(20,min_periods=1).mean()
    d["sma50"]=d.close.rolling(50,min_periods=1).mean()
    d["daily_return_pct"]=d.close.pct_change()*100
    d["normalized"]=d.close/d.close.iloc[0]*100
    d["volume_sma20"]=d.volume.rolling(20,min_periods=1).mean()
    first,last=float(d.close.iloc[0]),float(d.close.iloc[-1])
    recent=float(d.volume.tail(20).mean())
    prior=float(d.volume.iloc[-40:-20].mean()) if len(d)>=40 else float(d.volume.head(max(1,len(d)-20)).mean())
    vol_change=((recent/prior)-1)*100 if prior else None
    m={"observations":len(d),"start_date":d.date.iloc[0].date().isoformat(),"end_date":d.date.iloc[-1].date().isoformat(),
       "first_close":round(first,2),"latest_close":round(last,2),"cumulative_return_pct":round((last/first-1)*100,2),
       "latest_sma20":round(float(d.sma20.iloc[-1]),2),"latest_sma50":round(float(d.sma50.iloc[-1]),2),
       "latest_daily_return_pct":round(float(d.daily_return_pct.iloc[-1]),2) if pd.notna(d.daily_return_pct.iloc[-1]) else None,
       "recent_20_session_avg_volume":round(recent,2),"prior_period_avg_volume":round(prior,2),
       "volume_change_pct":round(vol_change,2) if vol_change is not None else None}
    return d,m
def compare_metrics(frames):
    return pd.concat([df.set_index("date")["normalized"].rename(sym) for sym,df in frames.items()],axis=1).sort_index().ffill()
