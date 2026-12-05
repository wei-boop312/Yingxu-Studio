import test from 'node:test';
import assert from 'node:assert/strict';
import {planDefaults,suggestedSlots} from '../src/studio/studioPlanDefaults.ts';

const reference={id:'top',role:'product',confirmed:true,physical_face:'TOP'};
const appearance={id:'appearance-v1',fact_key:'appearance',status:'confirmed',reference_ids:['top'],value:'Original surface'};
const project={image_use:'GALLERY',language:'en',facts:[appearance],references:[reference],slots:[]};
const slot={display_number:1,required_fact_keys:['appearance'],readiness:{status:'ready'},plan:null,plan_id:null,plan_stale:false};
test('guided defaults bind confirmed evidence and never invent unknown faces',()=>{
 const result=planDefaults({...project,references:[reference,{id:'unknown',role:'product',confirmed:true,physical_face:'UNKNOWN'}]},slot);
 assert.deepEqual(result.allowed_faces,['TOP']);assert.deepEqual(result.fact_version_ids,['appearance-v1']);assert.deepEqual(result.reference_ids,['top']);assert.equal(result.image_use,'MAIN');assert.equal(result.route,'manual_import');
 assert.equal(planDefaults({...project,references:[{...reference,physical_face:'UNKNOWN'}]},slot).allowed_faces.length,0);
});
test('unknown supplemental claims stay out and existing frozen choices are retained',()=>{
 const memory={id:'memory',fact_key:'memory_spec',status:'unknown',reference_ids:['memory-ref'],value:'Unverified 128GB',label:'Memory'};
 const result=planDefaults({...project,facts:[appearance,memory]}, {...slot,display_number:3});
 assert.deepEqual(result.fact_version_ids,['appearance-v1']);assert.ok(!result.goal.includes('128GB'));
 const frozen={...slot,plan:{goal:'Original frozen goal',copy:'Existing copy',facts:[{id:'old-fact'}],references:[{id:'top'}],allowed_faces:['TOP'],route:'comfyui',image_use:'DETAIL'}};
 assert.equal(planDefaults(project,frozen).goal,'Original frozen goal');assert.equal(planDefaults(project,frozen).route,'comfyui');assert.equal(planDefaults(project,frozen).image_use,'DETAIL');
});
test('batch suggestions skip missing evidence and already current plans',()=>{
 const ready={...slot,id:'ready'},missing={...slot,id:'missing',readiness:{status:'missing'}},current={...slot,id:'current',plan_id:'p',plan_stale:false},stale={...slot,id:'stale',plan_id:'old',plan_stale:true};
 assert.deepEqual(suggestedSlots({...project,slots:[ready,missing,current,stale]}).map(s=>s.id),['ready']);
 assert.deepEqual(suggestedSlots({...project,references:[],slots:[ready]}),[]);
});
test('stale plans rebind current fact versions for review and do not retain unsupported faces',()=>{
 const stale={...slot,plan_id:'old-plan',plan_stale:true,plan:{goal:'Original operator goal',copy:'',facts:[{id:'old-appearance',fact_key:'appearance'}],references:[{id:'removed'}],allowed_faces:['FRONT'],route:'comfyui'}};
 const result=planDefaults(project,stale);
 assert.deepEqual(result.fact_version_ids,['appearance-v1']);assert.deepEqual(result.reference_ids,['top']);assert.deepEqual(result.allowed_faces,[]);assert.equal(result.goal,'Original operator goal');
});
