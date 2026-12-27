// CPU-only local inference. Read credentials from the supervisor's pipe.
import {createInterface} from 'node:readline'
import {createServer} from 'node:http'
import {createRequire} from 'node:module'
import {pathToFileURL} from 'node:url'
import {join} from 'node:path'
const input=createInterface({input:process.stdin})
const config=JSON.parse(await new Promise(resolve=>input.once('line',resolve)))
input.on('close',()=>process.exit(0))
const local=createRequire(join(config.directory,'package.json'))
const {getLlama,LlamaChatSession}=await import(pathToFileURL(local.resolve('node-llama-cpp')))
const llama=await getLlama({gpu:false,build:'never',usePrebuiltBinaries:true})
const model=await llama.loadModel({modelPath:join(config.directory,'smol.gguf')})
let busy=false
const server=createServer(async(req,res)=>{
  if(req.url!=='/v1/chat/completions'||req.method!=='POST'||req.headers.authorization!=='Bearer '+config.key){
    res.writeHead(401);res.end();return
  }
  if(busy) {res.writeHead(503);res.end();return}
  busy=true
  let context
  try {
    let raw=''
    for await(const chunk of req){raw+=chunk;if(raw.length>262144) throw Error()}
    const [instructions,request]=JSON.parse(raw).messages
    const data=JSON.parse(request.content)
    const {input:question,...contextFields}=data
    const query=typeof question==='string' && question.trim() ? JSON.stringify(contextFields)+'\n\n'+question : JSON.stringify(data)
    if(typeof query!=='string'||query.length+instructions.content.length>1800) throw Error()
    context=await model.createContext({contextSize:1024,threads:3})
    const session=new LlamaChatSession({contextSequence:context.getSequence(),systemPrompt:instructions.content})
    const content=await session.prompt(query,{temperature:0,maxTokens:48})
    res.writeHead(200,{'Content-Type':'application/json'})
    res.end(JSON.stringify({choices:[{message:{role:'assistant',content}}]}))
  } catch { res.writeHead(400);res.end('{}') }
  finally { if(context)await context.dispose();busy=false }
})
server.listen(0,'127.0.0.1',()=>console.log(server.address().port))
