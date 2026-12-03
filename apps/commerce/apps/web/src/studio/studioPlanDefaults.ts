import type {Project,Slot} from './types';

const featureKeys:Record<number,string[]>={2:['memory_spec','chipset_spec'],3:['memory_spec'],4:['chipset_spec'],5:['playback_spec'],8:['wifi_bands_spec']};
const englishGoals=['Show the complete real product once on a pure white background, preserving its original shape and printed markings. Do not add promotional overlays.','Create a clear product overview using only confirmed product facts.','Present the confirmed memory and storage information without adding performance claims.','Present the confirmed processor specification without inventing internal hardware views.','Present the confirmed playback specification without implying certification or universal app support.','Show the evidenced product in a plausible unbranded usage setting without inventing included accessories.','Show a close detail of the evidenced product surface; do not invent unseen ports or faces.','Present a useful confirmed specification without inventing connection speed or compatibility.','Present the confirmed dimensions accurately, with checked labels and no invented physical views.','Show only the evidenced package contents; do not invent additional items or imply an exhaustive list.'];
export function planDefaults(project:Project,slot:Slot){
 const previousKeys=slot.plan?.facts.map(f=>f.fact_key||project.facts.find(current=>current.id===f.id)?.fact_key)||[];
 const keys=new Set([...slot.required_fact_keys,...previousKeys,...(featureKeys[slot.display_number]||[])]);
 const facts=project.facts.filter(f=>keys.has(f.fact_key)&&f.status==='confirmed');
 const preserve=slot.plan&&!slot.plan_stale;
 const references=new Set(preserve?slot.plan!.references.map(r=>r.id):facts.flatMap(f=>f.reference_ids));
 let usable=project.references.filter(r=>references.has(r.id)&&r.role==='product'&&r.confirmed&&r.physical_face!=='UNKNOWN');
 if(!usable.length){const primary=project.references.find(r=>r.role==='product'&&r.confirmed&&r.physical_face!=='UNKNOWN');if(primary){references.add(primary.id);usable=[primary]}}
 const goal=englishGoals[slot.display_number-1]||'Create an evidence-based image using the confirmed product appearance.';
 const summary=facts.filter(f=>f.fact_key!=='appearance').map(f=>f.label+': '+f.value).join('\n');
 const knownFaces=[...new Set(usable.map(r=>r.physical_face))];
 return {image_use:slot.plan?.image_use||(slot.display_number===1?'MAIN':project.image_use),goal:slot.plan?.goal||goal+'\nUse '+project.language+' for visual copy. Only show confirmed faces.'+(summary?'\nSelected confirmed source information:\n'+summary:''),copy:slot.plan?.copy||'',fact_version_ids:preserve?slot.plan!.facts.map(f=>f.id):facts.map(f=>f.id),reference_ids:[...references],allowed_faces:preserve?slot.plan!.allowed_faces:slot.plan?slot.plan.allowed_faces.filter(face=>knownFaces.includes(face)):knownFaces,route:slot.plan?.route||'manual_import'};
}
export function suggestedSlots(project:Project){return project.slots.filter(slot=>slot.readiness.status==='ready'&&!slot.plan_id&&!slot.plan_stale&&planDefaults(project,slot).allowed_faces.length>0)}
