"""Review browser fixtures: synthetic sources, deterministic model responses only."""
import asyncio
import json
import os
import sys
from pathlib import Path

repository = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repository / 'tests'))
from test_application import api
from test_case_packages import make_package
from test_review import complete
from amsagent.application import ApplicationService
from amsagent.application.http import serve
from amsagent.engines.agentic import AgentResponse
from amsagent.runtime import MiniSweAgentRunner

root = Path(os.environ['AMSAGENT_E2E_ROOT'])
root.mkdir(parents=True, exist_ok=True)
backend = api.__wrapped__()
state = next(backend)
service = ApplicationService(root / 'application')
ep = service.endpoint(state['config'])

async def agent_run(self, request):
    csv = next(p for p in request.input_files if p.endswith('.csv'))
    report = '# Clinical summary\n\nRetained opening summary.\n\n' + '\n\n'.join(f'## {t.id} — {t.question}\n\nAvailable record reviewed. See `{csv}`.' for t in request.tasks.tasks)
    (request.workspace / 'ANALYSIS.md').write_text(report)
    request.runtime_dir.mkdir(parents=True, exist_ok=True)
    messages = [
        {'role':'system','content':'Review the clinical record.'},
        {'role':'assistant','content':'Inspecting records.', 'reasoning_content':'Retained provider reasoning.'},
        {'role':'tool','content':f'Read `{csv}`.', 'extra':{'returncode':2}},
        {'role':'assistant','tool_calls':[{'function':{'name':'search_clinical_knowledge','arguments':'{"query":"blood culture"}'}}]},
        {'role':'user','content':'Tool request could not finish.', 'extra':{'interrupt_type':'FormatError'}},
    ]
    (request.runtime_dir / 'trajectory.json').write_text(json.dumps({'messages':messages,'info':{'model_calls':[], 'exit_status':'Submitted'}}))
    return AgentResponse()

MiniSweAgentRunner.run = agent_run
async def seed():
    ids={}
    for source in ('mimic','alf'):
        folder=root/source
        folder.mkdir(exist_ok=True)
        package,_=make_package(source,folder)
        case=service.import_packages([package])['outcomes'][0]['case_id']
        for engine in ('llm','agentic'):
            a=await complete(service,case,ep,engine=engine)
            with service.db() as db:
                a['status']='completed'
                service.put('analyses',a,db)
            ids[f'{source}-{engine}']=a['id']
    (root/'analyses.json').write_text(json.dumps(ids))
asyncio.run(seed())
try:
    serve(service,port=int(os.environ.get('AMSAGENT_E2E_PORT','8766')))
finally:
    backend.close()
