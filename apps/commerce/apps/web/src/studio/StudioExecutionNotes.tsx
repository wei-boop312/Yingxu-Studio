import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Empty,Input,Modal,Select,Space,Spin} from 'antd';
import {api,errorText} from '../api';
import type {ExecutionIntent} from './executionApi';

type Note={id:string;note:string;observed_status:string;created_at:string};
const labels:Record<string,string>={queued:'等待制作',preparing:'准备输入',submitting:'提交中',submitted:'执行中',uncertain:'状态待核实',succeeded:'已生成',failed:'失败',cancelled:'已取消'};
export function StudioExecutionNotes({records,readOnly}:{records:ExecutionIntent[];readOnly:boolean}){
 const [open,setOpen]=useState(false),[selected,setSelected]=useState<string>(),[text,setText]=useState('');
 const [notes,setNotes]=useState<Note[]>([]),[loading,setLoading]=useState(false),[saving,setSaving]=useState(false),[error,setError]=useState<string>();
 const intent=useRef<{execution:string;id:string;note:string}|undefined>(undefined);
 const read=useRef<AbortController|null>(null),write=useRef<AbortController|null>(null);
 const sequence=useRef(0);
 useEffect(()=>()=>{sequence.current++;read.current?.abort();write.current?.abort()},[]);
 const load=async(id:string)=>{
  read.current?.abort();const controller=new AbortController();read.current=controller;
  const version=++sequence.current;setLoading(true);setError(undefined);setNotes([]);
  try{
   const result=await api<{items:Note[]}>('/studio/executions/'+id+'/notes',{signal:controller.signal});
   if(version===sequence.current)setNotes(result.items);
  }catch(cause){if(!controller.signal.aborted&&version===sequence.current)setError(errorText(cause))}
  finally{if(version===sequence.current)setLoading(false)}
 };
 const save=async()=>{
  if(!selected||!text.trim()||saving||readOnly)return;
  if(intent.current?.execution!==selected||intent.current.note!==text)intent.current={execution:selected,id:crypto.randomUUID(),note:text};
  const request=intent.current!;const controller=new AbortController();write.current=controller;
  setSaving(true);setError(undefined);
  try{
   await api('/studio/executions/'+selected+'/notes',{
    method:'POST',body:JSON.stringify({id:request.id,note:request.note}),signal:controller.signal,
   },false);
   if(controller.signal.aborted)return;
   intent.current=undefined;setText('');await load(selected);
  }catch(cause){if(!controller.signal.aborted)setError(errorText(cause))}
  finally{if(!controller.signal.aborted)setSaving(false)}
 };
 return <>
  <Button disabled={!records.length} onClick={()=>setOpen(true)}>查看或记录处理意见</Button>
  <Modal title="执行处理记录" open={open} footer={<Button disabled={saving} onClick={()=>setOpen(false)}>关闭处理记录</Button>} onCancel={()=>!saving&&setOpen(false)}>
   <Space direction="vertical" style={{width:'100%'}}>
    <Alert type="info" showIcon message="处理意见只追加记录，不会改变执行或费用状态，也不会重新提交制作。"/>
    <Select style={{width:'100%'}} aria-label="选择执行记录" value={selected} disabled={saving}
     options={records.map(record=>({value:record.id,label:record.id.slice(0,8)+' · '+new Date(record.created_at).toLocaleString()}))}
     onChange={id=>{setSelected(id);setText('');intent.current=undefined;void load(id)}}/>
    {error&&<Alert type="error" showIcon message={error}/>}
    {loading?<Spin/>:notes.length?notes.map(note=><article key={note.id}><small>{new Date(note.created_at).toLocaleString()} · {labels[note.observed_status]||'状态待核实'}</small><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{note.note}</p></article>):<Empty description="暂无处理记录"/>}
    <small>显示所选执行最近100条记录。</small>
    <Input.TextArea aria-label="处理意见" value={text} maxLength={4000} disabled={readOnly||saving||!selected} onChange={event=>setText(event.target.value)}/>
    <Button type="primary" loading={saving} disabled={readOnly||!selected||!text.trim()} onClick={()=>void save()}>保存处理意见</Button>
   </Space>
  </Modal>
 </>;
}
