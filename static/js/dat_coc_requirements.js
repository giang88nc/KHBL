(() => {
  'use strict';
  const form=()=>document.getElementById('dc-save');
  function sync(editor){const f=editor.closest('form'),input=f?.elements.Requirements;if(input&&!input.disabled)input.value=f.elements.RequirementsEnabled?.checked?editor.innerHTML:'';}
  function refresh(f){
    if(!f)return;const editor=f.querySelector('[data-dc-rich-editor]'),toggle=f.elements.RequirementsEnabled;if(!editor||!toggle)return;
    const unlocked=f.dataset.editLocked!=='1',enabled=toggle.checked;
    editor.contentEditable=unlocked&&enabled?'true':'false';
    f.querySelectorAll('[data-dc-rich-command],[data-dc-rich-icon],[name=RequirementsTemplate]').forEach(el=>el.disabled=!unlocked||!enabled);
    const templates=JSON.parse(document.getElementById('dc-requirements-templates')?.textContent||'{}'),kind=f.elements.RequirementsTemplate.value||'pair';
    if(!f.dataset.requirementTemplate)f.dataset.requirementTemplate=kind;
    if(enabled&&!editor.textContent.trim()&&unlocked)editor.innerHTML=templates[kind]||'';
    f.querySelector('.dc-requirements-panel').classList.toggle('is-disabled',!enabled);
    sync(editor);
  }
  window.dcRefreshRequirements=refresh;
  const bind=()=>refresh(form());
  document.addEventListener('htmx:afterSwap',bind);document.addEventListener('DOMContentLoaded',bind);
  document.addEventListener('change',event=>{
    const f=form();if(!f||!f.contains(event.target))return;
    if(event.target.name==='RequirementsEnabled')refresh(f);
    if(event.target.name==='RequirementsTemplate'&&f.elements.RequirementsEnabled.checked&&f.dataset.editLocked!=='1'){
      const editor=f.querySelector('[data-dc-rich-editor]'),templates=JSON.parse(document.getElementById('dc-requirements-templates').textContent);
      f._requirementDrafts||={};const previous=f.dataset.requirementTemplate||'pair';f._requirementDrafts[previous]=editor.innerHTML;
      editor.innerHTML=f._requirementDrafts[event.target.value]??templates[event.target.value];f.dataset.requirementTemplate=event.target.value;sync(editor);
    }
  });
  document.addEventListener('input',event=>{if(event.target.matches('[data-dc-rich-editor]'))sync(event.target);});
  document.addEventListener('mousedown',event=>{if(event.target.closest('[data-dc-rich-command],[data-dc-rich-icon]'))event.preventDefault();});
  document.addEventListener('click',event=>{
    const button=event.target.closest('[data-dc-rich-command],[data-dc-rich-icon]');if(!button)return;
    const editor=button.closest('.dc-requirements-panel').querySelector('[data-dc-rich-editor]');if(editor.contentEditable!=='true')return;
    editor.focus();if(button.dataset.dcRichIcon)document.execCommand('insertText',false,button.dataset.dcRichIcon);else document.execCommand(button.dataset.dcRichCommand,false,null);sync(editor);
  });
  document.addEventListener('paste',event=>{const editor=event.target.closest('[data-dc-rich-editor]');if(!editor||editor.contentEditable!=='true')return;event.preventDefault();document.execCommand('insertText',false,event.clipboardData.getData('text/plain'));sync(editor);});
  document.addEventListener('submit',event=>{if(event.target.id==='dc-save'){const editor=event.target.querySelector('[data-dc-rich-editor]');if(editor)sync(editor);}},true);
})();
