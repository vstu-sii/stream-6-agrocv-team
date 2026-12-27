"use strict";
const el = id => document.getElementById(id);
const errors = {BUSY:"Модель занята. Повторите вручную чуть позже.", SESSION_EXPIRED:"Сессия истекла. Начните новую проверку.", INVALID_IMAGE:"Не удалось прочитать фото. Выберите другой снимок.",FORMAT:"Нужен JPEG или PNG.",SIZE:"Размер превышает 10 МБ."};
const steps = {pending:"Подготовка", original:"Анализ исходного снимка", segmentation:"Выделение листа", crop:"Проверка выделенного листа"};
let mode, uid, preview, drugs = [];
async function api(url, options) {
  const response = await fetch('/v1/' + url, options);
  const data = await response.json().catch(()=>({}));
  if (!response.ok) throw new Error(errors[data.detail] || "Запрос не выполнен. Повторите вручную.");
  return data;
}
function route() {
  const catalog = location.hash === "#catalog";
  el("photo").hidden = catalog;
  el("catalog").hidden = !catalog;
  for (const a of document.querySelectorAll('nav a')) {
    if (a.hash === (catalog ? "#catalog" : "#photo")) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  }
}
window.onhashchange=route;
route();
function clearPhoto(){
  if (preview) URL.revokeObjectURL(preview);
  el("preview").removeAttribute("src");
  el("preview").hidden=true;
  el("image").value="";
}
el("image").onchange=()=>{
  if (preview) URL.revokeObjectURL(preview);
  const file=el("image").files[0];
  el("preview").hidden=true;
  el("progress").textContent="";
  if (!file) return;
  if (file.size>10485760 || !["image/jpeg","image/png"].includes(file.type)){
    clearPhoto();
    el("progress").textContent="Выберите JPEG или PNG до 10 МБ.";
    return;
  }
  preview=URL.createObjectURL(file);
  el("preview").src=preview;
  el("preview").hidden=false;
};
el("upload").onsubmit=async event=>{
  event.preventDefault();
  const file=el("image").files[0];
  if (!file || el("send").disabled) return;
  for (const control of el("upload").elements) control.disabled=true;
  el("progress").textContent="Отправка фотографии…";
  const start=Date.now();
  try {
    const session=await api("session",{method:"POST"});
    if (session.mode!==mode) throw new Error("Режим изменился. Обновите страницу.");
    const params=new URLSearchParams({request_id:crypto.randomUUID()});
    uid=(await api("diagnoses?"+params,{method:"POST",body:file})).id;
    for (;;) {
      const row=await api("diagnoses/"+uid);
      if (row.state==="failed") throw new Error("Не удалось завершить диагностику. Повторите вручную.");
      if (row.state==="completed") {
        el("progress").textContent="";
        el("kind").textContent=mode==="mock"?"Тестовый пример · фото не анализировалось":"Предварительный результат";
        el("answer").textContent=row.result;
        el("next").textContent=row.warning
          ? row.warning+" Показана предварительная оценка только по исходному фото. Для полной проверки повторите диагностику."
          : row.source==="original"?"Лист выделить не удалось. Оценка по исходному фото. Переснимите лист.":row.source==="retake"?"Снимите лист крупнее на однотонном фоне и повторите проверку.":"Сверьте признаки с проверенным описанием. Для подтверждения обратитесь к специалисту.";
        el("thanks").textContent="";
        el("feedback").hidden=false;
        el("result").hidden=false;
        el("upload").hidden=true;
        clearPhoto();
        break;
      }
      el("progress").textContent=(steps[row.stage]||"Обработка")+" · "+Math.floor((Date.now()-start)/1000)+" с. Проверка может занять несколько минут.";
      await new Promise(resolve=>setTimeout(resolve,900));
    }
  } catch(e) {
    el("progress").textContent=e instanceof TypeError ? "Сервер недоступен. Проверьте соединение и повторите попытку." : e.message;
    el("send").textContent="Повторить проверку";
  } finally {
    for (const control of el("upload").elements) control.disabled=false;
  }
};
el("again").onclick=()=>{
  el("result").hidden=true;
  el("upload").hidden=false;
  el("send").textContent="Начать проверку";
  el("image").focus();
};
for (const button of document.querySelectorAll("[data-vote]")) button.onclick=async()=>{
  try{
    await api("diagnoses/"+uid+"/feedback",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({helpful:button.dataset.vote==="yes"})});
    el("feedback").hidden=true;
    el("thanks").textContent="Спасибо за отзыв!";
  }catch(e){el("thanks").textContent=e.message;}
};
function filter(){
  const list=el("cards");
  list.replaceChildren();
  const query=el("query").value.trim().toLowerCase().replaceAll("ё","е");
  for (const d of drugs){
    if (el("category").value && d.category!==el("category").value) continue;
    if (!(d.name+" "+d.active_substance).toLowerCase().replaceAll("ё","е").includes(query)) continue;
    const card=document.createElement("article");
    for(const [tag,value] of [["h2",d.name],["small",d.category+" · "+d.active_substance],["p",d.description],["a","Производитель · проверено "+d.source_updated_at]]){
      const node=document.createElement(tag);
      node.textContent=value;
      if(tag==="a"){node.href=d.source;node.target="_blank";node.rel="noopener noreferrer";}
      card.append(node);
    }
    list.append(card);
  }
  if(!list.children.length) list.textContent="Нет совпадений";
}
el("query").oninput=el("category").onchange=filter;
api("drugs").then(data=>{drugs=data;filter();}).catch(()=>el("cards").textContent="Справочник временно недоступен.");
fetch("/healthz").then(r=>r.json()).then(data=>{
  mode=data.mode;
  el("mode").textContent=mode==="mock"?"Тестовый режим · без модели":"Локальные модели";
  el("send").disabled=false;
}).catch(()=>el("mode").textContent="API недоступен. Обновите страницу.");
