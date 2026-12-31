"""Manual integration test with an installed model and the actual JS transport."""

from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from mananbot.api import start
from mananbot.agent import Manager

with tempfile.TemporaryDirectory() as temp:
    manager = Manager([Path(temp)])
    try:
        server = start(manager)
        try:
            subprocess.run(
                [
                    "node",
                    "-e",
                    """
const {createClient}=require('./extensions/vscode/client');
const client=createClient(null,()=>process.cwd());
(async()=>{
 const id=await client.submit(process.argv[1],'What is 31 plus 26? Give a single number.',true);
 for(let i=0;i<600;i++){
   const task=await client.status(id);
   if(task.status==='done' && task.read_only && /57/.test(task.result)){
     console.log('VS Code client received', task.result); return;
   }
   if(!['queued','running'].includes(task.status))throw Error(task.status+' '+task.result);
   await new Promise(resolve=>setTimeout(resolve,200));
 }
 throw Error('No completion within 120 seconds');
})().catch(e=>{console.error(e);process.exitCode=1;});
""",
                    temp,
                ],
                check=True,
                cwd=root,
                timeout=150,
            )
        finally:
            server.shutdown()
            server.server_close()
    finally:
        manager.close()
