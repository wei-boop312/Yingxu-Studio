import type {ExecutionConnection} from './StudioExecutionPanel';

const publicMessages=(value:unknown):string[]=>Array.isArray(value)
 ?value.filter((item):item is string=>typeof item==='string'&&item.length>0&&item.length<=300)
 :[];

/** Map observed diagnosis, keeping connectivity separate from execution permission. */
export function executionConnection(
 id:string,
 name:string,
 diagnosis:Record<string,unknown>|null,
 executionEnabled:boolean,
):ExecutionConnection{
 const status=typeof diagnosis?.state==='string'?diagnosis.state:'not_configured';
 const missingNodes=publicMessages(diagnosis?.missing_nodes);
 const missingModels=publicMessages(diagnosis?.missing_models);
 return {
  id,name,status,
  generationReady:executionEnabled===true&&status==='ready'
   &&diagnosis?.inference_ready===true&&diagnosis?.generation_template_verified===true,
  issues:[
   ...missingNodes.map(node=>'缺少节点：'+node),
   ...missingModels.map(model=>'缺少模型：'+model),
   ...publicMessages(diagnosis?.notices),
   ...(!executionEnabled?['尚未启用制作，请先确认目标与资源配置。']:[]),
  ],
 };
}
