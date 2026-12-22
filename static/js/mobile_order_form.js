(function(){
  document.querySelectorAll('[data-mobile-order-fields]:not([data-order-bound])').forEach(function(root){
    root.dataset.orderBound='1';
    const channel=()=>root.querySelector('[name=channel]:checked')?.value;
    const wedding=root.querySelector('[name=is_wedding],[name=wedding]');
    const hold=root.querySelector('[name=customer_hold]');
    function show(selector,visible){
      const block=root.querySelector(selector);
      if(!block)return;
      block.hidden=!visible;
      block.querySelectorAll('input,select,textarea').forEach(input=>input.disabled=!visible);
    }
    function update(){
      const online=channel()==='online';
      const isWedding=!!wedding?.checked;
      show('[data-online-row]',online);
      show('[data-hold-note]',!!hold?.checked);
      show('[data-wedding-row]',isWedding);
      show('[data-order-address]',online||isWedding);
      const socials=root.querySelectorAll('[name=social]');
      socials.forEach((radio,index)=>{radio.required=online&&index===0;});
    }
    root.addEventListener('change',update);
    update();
  });
  document.querySelectorAll('[data-pickup-confirm]').forEach(function(checkbox){
    const form=checkbox.closest('form');
    if(!form||form.dataset.pickupAckBound)return;
    form.dataset.pickupAckBound='1';
    const label=checkbox.closest('[data-pickup-ack]');
    const save=form.querySelector('[data-pickup-save]');
    const hold=form.querySelector('[name=customer_hold]');
    const alwaysConfirm=form.dataset.wasHold==='1'||form.hasAttribute('data-pickup-confirm-form');
    const fees=form.querySelectorAll('[data-shipping-money]');
    const total=form.querySelector('[data-shipping-total]');
    const formatMoney=value=>value.toString().replace(/\B(?=(\d{3})+(?!\d))/g,'.');
    function updateFees(){
      let sum=0n,valid=true;
      fees.forEach(input=>{
        const raw=input.value.trim();
        const digits=raw.replace(/[.,]/g,'')||'0';
        const ok=/^[0-9.,]*$/.test(raw)&&digits.length<=18;
        input.setCustomValidity(ok?'':'Phí giao hàng phải là số tiền nguyên, không âm, tối đa 18 chữ số.');
        if(ok){const money=BigInt(digits);input.value=formatMoney(money);sum+=money;}else valid=false;
      });
      if(total)total.value=valid?formatMoney(sum):'—';
      if(valid&&sum>999999999999999999n)fees[0]?.setCustomValidity('Tổng phí giao hàng vượt giới hạn lưu trữ.');
    }
    fees.forEach(input=>input.addEventListener('input',updateFees));updateFees();
    const fillReceiver=form.querySelector('[data-pickup-fill-receiver]');
    if(fillReceiver)fillReceiver.onclick=()=>{
      form.querySelector('[name=pickup_receiver_name]').value=fillReceiver.dataset.customerName||'';
      form.querySelector('[name=pickup_receiver_phone]').value=fillReceiver.dataset.customerPhone||'';
      form.dispatchEvent(new Event('change',{bubbles:true}));
    };
    function sync(){
      const required=alwaysConfirm||!!hold?.checked;
      label.hidden=!required;
      checkbox.disabled=!required;
      checkbox.required=required;
      const photo=form.querySelector('[data-pickup-photo]');
      const hasPhoto=!photo||!!form.querySelector('[name=pickup_image]')?.files.length||form.querySelector('[name=pickup_image_keep]')?.value==='1';
      const delivery=form.querySelector('[data-pickup-delivery]');
      let needsEmployee=false;
      if(delivery){
        const delivered=form.querySelector('[name=confirmed]:checked')?.value==='1';
        delivery.hidden=!delivered;
        delivery.querySelectorAll('input,select,textarea').forEach(input=>input.disabled=!delivered);
        needsEmployee=delivered&&form.querySelector('[name=pickup_method]:checked')?.value==='employee';
        const employeeRow=delivery.querySelector('[data-pickup-employee]');
        const employee=employeeRow.querySelector('select');
        employeeRow.hidden=!needsEmployee;employee.disabled=!needsEmployee;employee.required=needsEmployee;
        const receiver=delivery.querySelector('[data-pickup-receiver]');
        if(receiver){
          const needsReceiver=delivered&&form.querySelector('[name=pickup_method]:checked')?.value!=='store';
          receiver.hidden=!needsReceiver;
          receiver.querySelectorAll('input').forEach(input=>{input.disabled=!needsReceiver;input.required=needsReceiver;});
        }
      }
      save.disabled=(required&&!checkbox.checked)||!hasPhoto||(needsEmployee&&!form.querySelector('[name=pickup_employee_id]').value);
    }
    form.addEventListener('change',sync);
    sync();
  });
})();
