from fastapi import FastAPI,HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel,Field
from .mcp_client import NSEConnection
from .research import ResearchInputError,run_research
app=FastAPI(title="NSE Educational Stock Research API",version="0.1")
class ResearchRequest(BaseModel):
    query:str
    symbols:list[str]|None=None
    period_days:int=Field(default=365,ge=30,le=1825)
@app.get("/",include_in_schema=False)
def root(): return RedirectResponse(url="/docs")
@app.get("/health")
def health(): return {"status":"ok"}
@app.get("/mcp/tools")
async def mcp_tools():
    try:
        async with NSEConnection() as c: return {"tools":await c.list_tools()}
    except Exception as e: raise HTTPException(502,str(e))
@app.post("/research")
async def research(req:ResearchRequest):
    try:
        report,_,_,path=await run_research(req.query,req.symbols,req.period_days)
        return {"report":report,"saved_report":path}
    except ResearchInputError as e:
        raise HTTPException(422,str(e))
    except Exception as e: raise HTTPException(502,str(e))
