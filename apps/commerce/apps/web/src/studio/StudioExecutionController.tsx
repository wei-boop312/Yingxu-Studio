import {useCallback,useEffect,useRef,useState} from 'react';
import {ApiError,errorText} from '../api';
import type {Project,Slot} from './types';
import {StudioExecutionPanel} from './StudioExecutionPanel';
import {StudioExecutionNotes} from './StudioExecutionNotes';
import {executionConnection} from './executionView';
import {cancelExecution,createExecution,diagnoseExecution,executionConfig,executionHistory,executionIntentId,executionRequestKey} from './executionApi';
import type {ExecutionConfig,ExecutionIntent,InferenceRequest} from './executionApi';

type Pending=Record<string,string>;
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const terminal=new Set(['succeeded','failed','cancelled']);
const faces:Record<string,string>={FRONT:'正面',BACK:'背面',LEFT:'左面',RIGHT:'右面',TOP:'顶面',BOTTOM:'底面'};
const sources=(slot:Slot)=>Array.from(new Map((slot.plan?.references.filter(ref=>ref.role==='product'&&ref.confirmed===true
 &&slot.plan!.allowed_faces.includes(ref.physical_face)&&ref.physical_face!=='UNKNOWN')||[])
 .map(ref=>[ref.asset_version_id,ref])).values());

export function StudioExecutionController({owner,project,readOnly=false,onProjectRefresh}:{
 owner:string;project:Project;readOnly?:boolean;onProjectRefresh:()=>Promise<void>;
}){
 const [config,setConfig]=useState<ExecutionConfig>();
 const [diagnosis,setDiagnosis]=useState<Record<string,unknown>|null>(null);
 const [records,setRecords]=useState<ExecutionIntent[]>([]);
 const [pending,setPending]=useState<Pending>({});
 const [resolved,setResolved]=useState<string[]>([]);
 const [selectedSources,setSelectedSources]=useState<Record<string,string>>({});
 const [loading,setLoading]=useState(true),[loaded,setLoaded]=useState(false),[error,setError]=useState<string>();
 const sequence=useRef(0),diagnosedProfile=useRef<string|null>(null);
 const storageKey='yingxu.execution.pending.'+owner+'.'+project.id;
 const readPending=useCallback(():Pending=>{
  const raw=localStorage.getItem(storageKey);
  if(raw===null)return {};
  const value:unknown=JSON.parse(raw);
  if(!value||typeof value!=='object'||Array.isArray(value)
   ||Object.entries(value).some(([slot,id])=>!uuid.test(slot)||typeof id!=='string'||!uuid.test(id)))throw Error('本地待核实记录无法读取，请先保留并核对记录。');
  return value as Pending;
 },[storageKey]);
 const updatePending=useCallback(async(change:(current:Pending)=>Pending)=>{
  if(!navigator.locks)throw Error('当前浏览器无法安全保存制作意图，请更换支持此功能的浏览器。');
  return navigator.locks.request(storageKey,()=>{
   const value=change(readPending());localStorage.setItem(storageKey,JSON.stringify(value));return value;
  });
 },[readPending,storageKey]);
 const load=useCallback(async(signal:AbortSignal)=>{
  const token=++sequence.current;setLoading(true);setError(undefined);
  try{
   const local=readPending();
   const [configRead,historyRead]=await Promise.allSettled([executionConfig(signal),executionHistory(project.id,signal)]);
   if(historyRead.status==='rejected')throw historyRead.reason;
   const nextRecords=historyRead.value,nextConfig=configRead.status==='fulfilled'?configRead.value:undefined;
   const known=new Set(nextRecords.map(record=>record.id));
   const settled=Object.keys(local).filter(slot=>known.has(local[slot]));
   const nextPending=settled.length?await updatePending(current=>Object.fromEntries(
    Object.entries(current).filter(([,id])=>!known.has(id)),
   )):local;
   if(signal.aborted||token!==sequence.current)return;
   if(!nextConfig||nextConfig.profile_sha256!==diagnosedProfile.current)setDiagnosis(null);
   setConfig(nextConfig);setRecords(nextRecords);setPending(nextPending);setResolved(settled);setLoaded(true);
   if(configRead.status==='rejected')setError('执行配置暂不可读，已更新制作记录。请恢复配置后重新检查；提交前的尝试仍可按记录取消。');
  }catch(cause){
   if(!signal.aborted&&token===sequence.current){setLoaded(false);setError(errorText(cause))}
   throw cause;
  }finally{if(!signal.aborted&&token===sequence.current)setLoading(false)}
 },[project.id,readPending,updatePending]);
 useEffect(()=>{
  const controller=new AbortController();void load(controller.signal).catch(()=>{});
  return()=>{sequence.current++;controller.abort()};
 },[load]);

 const connection=config?.configured?executionConnection('local','ComfyUI · '+config.profile_id,
  diagnosis||{state:'version_unverified',notices:['请检查当前连接与资源后再开始制作。']},config.execution_enabled):undefined;
 const sourceId=(slot:Slot)=>{
  const options=sources(slot);const selected=selectedSources[slot.id];
  return options.some(ref=>ref.asset_version_id===selected)?selected:options.length===1?options[0].asset_version_id:undefined;
 };
 const slots=project.slots.map(slot=>{
  const candidates=sources(slot),selected=sourceId(slot);
  const attempts=records.filter(record=>record.slot_id===slot.id);
  const reasons:string[]=[];
  if(!slot.plan_id||!slot.plan)reasons.push('请先保存逐图计划。');
  else if(slot.plan.route!=='comfyui')reasons.push('当前计划使用人工导入或离线样例路线。');
  if(slot.plan_stale)reasons.push('计划依据已变化，请重新核对并保存。');
  if(slot.readiness.status!=='ready')reasons.push('当前图号仍缺少已确认资料。');
  if(!selected)reasons.push(candidates.length?'请选择本次制作原图。':'冻结计划中没有可用于本次视角的已确认商品原图。');
  if(pending[slot.id])reasons.push('提交结果待核实；刷新只查询记录，不会再次提交。');
  return {id:slot.id,number:slot.display_number,title:slot.title,
   canSubmit:loaded&&!reasons.length&&!attempts.some(attempt=>!terminal.has(attempt.status)),
   blockedReasons:reasons,pendingSubmission:!!pending[slot.id],selectedSourceId:selected,
   sourceOptions:candidates.map(ref=>({value:ref.asset_version_id,label:(faces[ref.physical_face]||ref.physical_face)+' · '+ref.sha256.slice(0,10)})),
   attempts:attempts.map(attempt=>({id:attempt.id,status:attempt.status,createdAt:attempt.created_at,
    canCancel:attempt.can_cancel===true,detail:attempt.cancel_requested?'取消请求已记录，等待确认。':undefined})),
  };
 });

 const submit=async(slotId:string,_connectionId:string,signal:AbortSignal)=>{
  const slot=project.slots.find(item=>item.id===slotId),view=slots.find(item=>item.id===slotId);
  if(readOnly||!loaded||!connection?.generationReady||!config?.profile_id||!config.profile_sha256||!slot?.plan_id||!view?.canSubmit)throw Error('当前计划或执行目标尚未就绪，请刷新并核对。');
  const source=sourceId(slot);if(!source)throw Error('请先选择冻结计划中的制作原图。');
  const previous=records.find(record=>record.slot_id===slotId)?.id||null;
  const body:InferenceRequest={expected_revision:project.revision,plan_id:slot.plan_id,previous_intent_id:previous,
   source_asset_version_id:source,execution_kind:'image_inference',profile_id:config.profile_id,
   expected_profile_sha256:config.profile_sha256,confirmed_target_execution:true};
  const key=await executionRequestKey(owner,project.id,slotId,body,previous);
  const expectedId=await executionIntentId(owner,key);
  if(signal.aborted)return;
  // Durable exact identity is recorded before the request. Another tab uses
  // the same lock; losing the HTTP reply cannot silently erase this attempt.
  const local=await updatePending(current=>({...current,[slotId]:expectedId}));setPending(local);
  if(signal.aborted){
   await updatePending(current=>Object.fromEntries(Object.entries(current).filter(([slot,id])=>slot!==slotId||id!==expectedId)));
   return;
  }
  try{
   const created=await createExecution(project.id,slotId,body,key,signal);
   if(created.id!==expectedId)throw Error('制作意图身份与本次请求不一致，请保留记录并核对。');
  }catch(cause){
   if(cause instanceof ApiError&&[400,401,403,404,409,422].includes(cause.status)){
    const remaining=await updatePending(current=>Object.fromEntries(Object.entries(current).filter(([slot,id])=>slot!==slotId||id!==expectedId)));
    if(!signal.aborted){
     setPending(remaining);
     if(cause.code==='previous_execution_changed_refresh_required')setError('制作记录已变化，请刷新记录后再开始制作。');
     if(['profile_id_not_bound_to_target','profile_sha256_not_bound_to_target','inference_execution_not_confirmed'].includes(cause.code)){
      setDiagnosis(null);diagnosedProfile.current=null;
      setError('执行配置已变化，请刷新并重新检查目标与资源后再确认制作。');
     }
    }
   }
   throw cause;
  }
  // The exact intent has been acknowledged. A subsequent GET failure must
  // not misclassify that acknowledged submission as a lost POST response.
  try{await load(signal);if(!signal.aborted)await onProjectRefresh()}
  catch{if(!signal.aborted)setError('制作意图已保存，记录刷新尚未完成，请刷新核对。')}
 };
 return <><StudioExecutionPanel projectId={project.id} connections={connection?[connection]:[]}
  selectedConnectionId={connection?.id} onSelectConnection={()=>{}}
  slots={slots} loading={loading} readOnly={readOnly||!loaded} error={error}
  resolvedSubmissionSlots={resolved} onSelectSource={(slot,id)=>setSelectedSources(current=>({...current,[slot]:id}))}
  onRefresh={async signal=>{await load(signal);if(!signal.aborted)await onProjectRefresh()}}
  onDiagnose={async(_id,signal)=>{
   setError(undefined);
   const current=await executionConfig(signal),result=await diagnoseExecution(signal);
   if(signal.aborted)return;
   setConfig(current);setDiagnosis(result.verdict);diagnosedProfile.current=current.profile_sha256;
  }}
  onSubmit={submit}
  onCancel={async(id,signal)=>{
   if(readOnly||!loaded||!records.some(record=>record.id===id&&record.can_cancel===true))throw Error('本次尝试当前不能取消，请刷新记录。');
   await cancelExecution(id,signal);await load(signal);if(!signal.aborted)await onProjectRefresh();
  }}/><StudioExecutionNotes key={project.id} records={records} readOnly={readOnly||!loaded}/></>
}
