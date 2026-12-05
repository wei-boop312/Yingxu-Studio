import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Empty,Select,Skeleton,Space,Tag} from 'antd';
import {ApiError,errorText} from '../api';
import './execution.css';

export type ExecutionConnection={id:string;name:string;status:string;issues:string[];generationReady:boolean};
export type ExecutionAttempt={id:string;status:string;createdAt:string;canCancel:boolean;detail?:string};
export type ExecutionSlot={id:string;number:number;title:string;canSubmit:boolean;blockedReasons:string[];attempts:ExecutionAttempt[];pendingSubmission?:boolean;sourceOptions?:{value:string;label:string}[];selectedSourceId?:string};
export type StudioExecutionPanelProps={
 projectId:string;
 connections:ExecutionConnection[];
 selectedConnectionId?:string;
 slots:ExecutionSlot[];
 loading:boolean;
 readOnly?:boolean;
 error?:string;
 resolvedSubmissionSlots?:string[];
 onSelectSource?:(slotId:string,sourceId:string)=>void;
 onSelectConnection:(id:string)=>void;
 onRefresh:(signal:AbortSignal)=>Promise<void>;
 onDiagnose:(connectionId:string,signal:AbortSignal)=>Promise<void>;
 onSubmit:(slotId:string,connectionId:string,signal:AbortSignal)=>Promise<void>;
 onCancel:(attemptId:string,signal:AbortSignal)=>Promise<void>;
};

const states:Record<string,{label:string;color:string}>={
 queued:{label:'等待制作',color:'default'},
 preparing:{label:'准备输入',color:'processing'},
 submitting:{label:'正在提交，请勿重复制作',color:'processing'},
 submitted:{label:'执行中',color:'processing'},
 uncertain:{label:'状态待核实',color:'warning'},
 unknown:{label:'状态待核实',color:'warning'},
 succeeded:{label:'已生成，等待审核',color:'default'},
 failed:{label:'制作失败',color:'error'},
 cancelled:{label:'已取消',color:'default'},
};
const connectionLabels:Record<string,string>={
 ready:'诊断通过',disconnected:'连接不可用',authentication_failed:'认证失败',
 missing_nodes:'缺少所需节点',missing_models:'缺少所需模型',incompatible:'版本或能力不兼容',
 not_configured:'尚未配置目标',unreachable:'无法连接目标',authentication_required:'认证未通过',
 incompatible_response:'目标响应不兼容',version_unverified:'目标版本待确认',
 version_not_accepted:'目标版本不在支持范围',
};
const terminal=new Set(['succeeded','failed','cancelled']);

/** Callback-only view: the owner binds authenticated business APIs, never /prompt. */
export function StudioExecutionPanel(props:StudioExecutionPanelProps){
 const {projectId,connections,selectedConnectionId,slots,loading,readOnly=false}=props;
 const [pending,setPending]=useState<string>();
 const [actionError,setActionError]=useState<string>();
 const [uncertainSlots,setUncertainSlots]=useState<Set<string>>(()=>new Set());
 const active=useRef<AbortController|null>(null);
 const resolutionKey=JSON.stringify(props.resolvedSubmissionSlots||[]);
 useEffect(()=>{
  const resolved:string[]=JSON.parse(resolutionKey);
  setUncertainSlots(previous=>{
   const next=new Set(previous);resolved.forEach(id=>next.delete(id));
   return next.size===previous.size?previous:next;
  });
 },[resolutionKey]);
 useEffect(()=>{
  setPending(undefined);setActionError(undefined);setUncertainSlots(new Set());
  return()=>{active.current?.abort();active.current=null};
 },[projectId]);
 const connection=connections.find(item=>item.id===selectedConnectionId);
 const generationReady=connection?.status==='ready'&&connection.generationReady;
 const locked=loading||readOnly||!!pending;
 const run=async(key:string,action:(signal:AbortSignal)=>Promise<void>,submittedSlot?:string,allowReadOnly=false)=>{
  if(active.current||loading||(readOnly&&!allowReadOnly))return;
  const controller=new AbortController();active.current=controller;
  setPending(key);setActionError(undefined);
  try{await action(controller.signal)}catch(error){
   // Transport failure does not prove rejection. Never repeat a submission here.
   if(!controller.signal.aborted){
    const rejected=error instanceof ApiError&&[400,401,403,404,409,422].includes(error.status);
    if(submittedSlot&&!rejected)setUncertainSlots(previous=>new Set([...previous,submittedSlot]));
    setActionError(rejected?errorText(error):'操作结果尚未确认。请刷新记录核对，避免重复提交。');
   }
  }finally{
   if(active.current===controller){active.current=null;setPending(undefined)}
  }
 };
 return <section className="studio-execution" aria-label="制作执行">
  <header className="execution-heading">
   <div><h3>制作执行</h3><p>制作结果先进入待审核，通过逐图审核后才可正式交付。</p></div>
   <Button disabled={loading||!!pending} loading={pending==='refresh'} onClick={()=>void run('refresh',props.onRefresh,undefined,true)}>刷新执行记录</Button>
  </header>
  {(props.error||actionError)&&<Alert type="warning" showIcon title={props.error||actionError}/>}
  {readOnly&&<Alert type="info" title="当前为只读状态，可查看已保存的制作记录。"/>}
  <div className="execution-target">
   <div className="execution-target-select">
    <label htmlFor="studio-execution-target">执行目标</label>
    <Select id="studio-execution-target" aria-label="执行目标" value={selectedConnectionId}
     placeholder="选择已配置的执行目标" disabled={locked}
     options={connections.map(item=>({value:item.id,label:item.name}))}
     onChange={props.onSelectConnection}/>
   </div>
   <Button disabled={locked||!connection} loading={pending==='diagnose'}
    onClick={()=>connection&&void run('diagnose',signal=>props.onDiagnose(connection.id,signal))}>检查连接与资源</Button>
   {connection&&<Tag color={generationReady?'default':'warning'}>
    {connectionLabels[connection.status]||'尚未确认执行能力'}
   </Tag>}
  </div>
  {connection&&!generationReady&&<Alert type="warning" title="暂不可开始制作"
   description={connection.issues.length?<ul>{connection.issues.map((issue,index)=><li key={index}>{issue}</li>)}</ul>:'请先检查目标连接、节点及模型资源。'}/>}
  {loading?<Skeleton active paragraph={{rows:4}}/>:!slots.length?
   <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="保存逐图计划后，在这里开始制作。"/>:
   <ol className="execution-slots">{slots.map(slot=>{
    // Unknown states are deliberately treated as unresolved, never retryable.
    const unresolved=slot.pendingSubmission||uncertainSlots.has(slot.id)||slot.attempts.some(attempt=>!terminal.has(attempt.status));
    const canSubmit=!!generationReady&&slot.canSubmit&&!unresolved;
    return <li key={slot.id} className="execution-slot">
     <div className="execution-slot-heading">
      <div><span className="execution-slot-number">图 {slot.number}</span><strong>{slot.title}</strong></div>
      <Button type="primary" disabled={locked||!canSubmit} loading={pending==='submit:'+slot.id}
       onClick={()=>connection&&canSubmit&&void run('submit:'+slot.id,signal=>props.onSubmit(slot.id,connection.id,signal),slot.id)}>
       {slot.attempts.length?'新建制作尝试':'开始制作'}
      </Button>
     </div>
     {!!slot.sourceOptions?.length&&<div className="execution-source"><label htmlFor={'execution-source-'+slot.id}>本次制作原图</label>
      <Select id={'execution-source-'+slot.id} aria-label={'图'+slot.number+'制作原图'}
       placeholder="选择冻结计划中的商品原图" value={slot.selectedSourceId} options={slot.sourceOptions}
       disabled={locked||!!unresolved} onChange={id=>props.onSelectSource?.(slot.id,id)}/>
     </div>}
     {slot.blockedReasons.length>0&&<ul className="execution-reasons">{slot.blockedReasons.map((reason,index)=><li key={index}>{reason}</li>)}</ul>}
     {unresolved&&<p className="execution-note">已有尝试尚未结束。刷新记录可查询进度，不会再次提交制作。</p>}
     <ul className="execution-attempts">{slot.attempts.map(attempt=>{
      const state=states[attempt.status]||{label:'状态待核实',color:'warning'};
      const cancellable=attempt.canCancel&&['queued','preparing','submitted'].includes(attempt.status);
      return <li key={attempt.id}>
       <div><Tag color={state.color}>{state.label}</Tag><time dateTime={attempt.createdAt}>{attempt.createdAt}</time></div>
       {attempt.detail&&<p>{attempt.detail}</p>}
       {cancellable&&<Space><Button danger disabled={locked} loading={pending==='cancel:'+attempt.id}
        onClick={()=>void run('cancel:'+attempt.id,signal=>props.onCancel(attempt.id,signal))}>取消本次尝试</Button></Space>}
      </li>;
     })}</ul>
    </li>;
   })}</ol>}
 </section>;
}
