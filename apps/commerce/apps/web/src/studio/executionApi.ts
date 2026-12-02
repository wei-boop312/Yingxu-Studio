import {api} from '../api';

export type ExecutionConfig={configured:boolean;profile_id:string|null;profile_sha256:string|null;execution_enabled:boolean};
export type ExecutionIntent={
 id:string;project_id:string;slot_id:string;plan_id:string;source_asset_version_id:string;
 profile_id:string;execution_kind:string;status:string;cancel_requested:boolean;
 created_at:string;updated_at:string;can_cancel:boolean;previous_intent_id:string|null;
};
export type CreatedExecutionIntent=Omit<ExecutionIntent,'source_asset_version_id'|'can_cancel'>&{idempotent_replay:boolean};
export type InferenceRequest={
 expected_revision:number;plan_id:string;source_asset_version_id:string;previous_intent_id:string|null;
 execution_kind:'image_inference';profile_id:string;expected_profile_sha256:string;confirmed_target_execution:true;
};

const projectPath=(id:string)=>'/studio/projects/'+encodeURIComponent(id);

export const executionConfig=(signal:AbortSignal)=>api<ExecutionConfig>('/studio/connections/local',{signal});

/** Configuration reads and history refreshes never probe or submit to a host. */
export async function executionHistory(projectId:string,signal:AbortSignal):Promise<ExecutionIntent[]>{
 const items:ExecutionIntent[]=[];
 const cursors=new Set<string>();
 let before:string|undefined;
 for(let page=0;page<50;page++){
  const query=before?'?before='+encodeURIComponent(before):'';
  const result=await api<{items:ExecutionIntent[];next_cursor:string|null}>(projectPath(projectId)+'/executions'+query,{signal});
  if(!Array.isArray(result.items)||result.items.some(item=>item.project_id!==projectId))throw Error('制作记录与当前项目不一致，请重新加载。');
  items.push(...result.items);
  if(result.next_cursor===null)return items;
  if(typeof result.next_cursor!=='string'||!result.next_cursor||cursors.has(result.next_cursor))throw Error('制作记录分页异常，请重新加载。');
  cursors.add(result.next_cursor);before=result.next_cursor;
 }
 // Partial history could hide an active intent. Do not allow the caller to
 // mistake a truncated list for an empty/fully reconciled execution history.
 throw Error('制作记录较多，尚未完整加载。请先核对记录后再开始制作。');
}

export const diagnoseExecution=(signal:AbortSignal)=>api<{configured:boolean;verdict:Record<string,unknown>}>(
 '/studio/connections/local/diagnose',{method:'POST',signal},false,
);

/** Stable across tabs for the same explicit attempt; a new attempt binds its predecessor. */
export async function executionRequestKey(
 owner:string,projectId:string,slotId:string,body:InferenceRequest,previousIntentId:string|null,
):Promise<string>{
 const input=JSON.stringify({
  version:1,owner,projectId,slotId,previousIntentId,
  expected_revision:body.expected_revision,plan_id:body.plan_id,
  source_asset_version_id:body.source_asset_version_id,execution_kind:body.execution_kind,
  profile_id:body.profile_id,expected_profile_sha256:body.expected_profile_sha256,
  confirmed_target_execution:body.confirmed_target_execution,
 });
 const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(input));
 return 'studio-exec:'+Array.from(new Uint8Array(hash),byte=>byte.toString(16).padStart(2,'0')).join('');
}

export function createExecution(projectId:string,slotId:string,body:InferenceRequest,key:string,signal:AbortSignal){
 if(body.execution_kind!=='image_inference'||body.confirmed_target_execution!==true
  ||!/^[0-9a-f]{64}$/.test(body.expected_profile_sha256)||!key)throw Error('请先确认本次制作目标与请求。');
 // Do not replay a mutating request automatically, including after auth refresh.
 return api<CreatedExecutionIntent>(projectPath(projectId)+'/slots/'+encodeURIComponent(slotId)+'/executions',{
  method:'POST',body:JSON.stringify(body),headers:{'Idempotency-Key':key},signal,
 },false);
}

export const cancelExecution=(id:string,signal:AbortSignal)=>api<unknown>(
 '/studio/executions/'+encodeURIComponent(id)+'/cancel',{method:'POST',signal},false,
);

/** Same UUIDv5 identity as the API, so a lost reply can be reconciled by exact ID. */
export async function executionIntentId(owner:string,key:string):Promise<string>{
 if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(owner))throw Error('用户身份无效，请重新登录。');
 const namespace=Uint8Array.from(owner.replaceAll('-','').match(/../g)!,value=>parseInt(value,16));
 const name=new TextEncoder().encode('studio-execution:'+key);
 const input=new Uint8Array(namespace.length+name.length);input.set(namespace);input.set(name,namespace.length);
 const bytes=new Uint8Array(await crypto.subtle.digest('SHA-1',input)).slice(0,16);
 bytes[6]=(bytes[6]&15)|80;bytes[8]=(bytes[8]&63)|128;
 const hex=Array.from(bytes,byte=>byte.toString(16).padStart(2,'0')).join('');
 return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');
}
