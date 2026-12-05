import {useEffect,useState} from 'react';
import {Alert,Button,Form,InputNumber,Modal,Select,Space} from 'antd';
import {api,errorText} from '../api';
import type {Project} from './types';

export function StudioOutputSpec({project,disabled,onRefresh}:{
 project:Project;disabled:boolean;onRefresh:()=>Promise<void>;
}){
 const [open,setOpen]=useState(false),[saving,setSaving]=useState(false),[error,setError]=useState<string>();
 const [form]=Form.useForm<Project['output_spec']>();
 useEffect(()=>{setOpen(false);setError(undefined)},[project.id]);
 const save=async(output:Project['output_spec'])=>{
  if(disabled||saving)return;
  setSaving(true);setError(undefined);
  try{
   await api('/studio/projects/'+project.id+'/output-spec',{
    method:'PUT',body:JSON.stringify({expected_revision:project.revision,output}),
   },false);
   await onRefresh();setOpen(false);
  }catch(cause){setError(errorText(cause))}finally{setSaving(false)}
 };
 return <>
  <Button disabled={disabled||saving} onClick={()=>{form.setFieldsValue(project.output_spec);setError(undefined);setOpen(true)}}>修改交付规格</Button>
  <Modal title="修改交付规格" open={open} footer={null} onCancel={()=>!saving&&setOpen(false)}>
   <Alert type="info" showIcon message="规格变化后，已有计划与审核资格将失效。请重新保存计划、制作并审核后交付。"/>
   {error&&<Alert type="error" showIcon message={error}/>}
   <Form form={form} layout="vertical" onFinish={save} disabled={disabled||saving}>
    <Space wrap>
     <Form.Item label="宽度像素" name="width" rules={[{required:true}]}><InputNumber min={64} max={5000} precision={0}/></Form.Item>
     <Form.Item label="高度像素" name="height" rules={[{required:true}]}><InputNumber min={64} max={5000} precision={0}/></Form.Item>
    </Space>
    <Form.Item label="图片格式" name="format" rules={[{required:true}]}><Select options={[{value:'jpeg',label:'JPEG'},{value:'png',label:'PNG'}]}/></Form.Item>
    <Form.Item label="单文件上限（字节）" name="max_bytes" rules={[{required:true}]}><InputNumber min={10000} max={20000000} precision={0} style={{width:'100%'}}/></Form.Item>
    <Button type="primary" htmlType="submit" loading={saving}>保存交付规格</Button>
   </Form>
  </Modal>
 </>;
}
