;(() => {
	const stylesheetSelector = "link[rel=stylesheet]"
	const loaded = new Set(Array.from(document.querySelectorAll(stylesheetSelector)).map(link => link.href))
	const version = "1796111368028"
	const findLoadedLink = href => Array.from(document.querySelectorAll(stylesheetSelector)).find(link => link.href === href)
	const removeAfterLoad = (freshLink, staleLink) => {
		const remove = () => staleLink.remove()
		if (freshLink.sheet) {
			requestAnimationFrame(remove)
			return
		}
		freshLink.addEventListener("load", remove, { once: true })
	}
	for (const link of Array.from(document.querySelectorAll(stylesheetSelector))) {
		const url = new URL(link.href, location.href)
		if (url.origin !== location.origin || url.searchParams.get("v") === version) continue
		url.searchParams.set("v", version)
		if (loaded.has(url.href)) {
			const freshLink = findLoadedLink(url.href)
			if (freshLink && freshLink !== link) removeAfterLoad(freshLink, link)
			continue
		}
		const freshLink = document.createElement("link")
		freshLink.rel = "stylesheet"
		freshLink.href = url.href
		link.parentNode?.insertBefore(freshLink, link.nextSibling)
		loaded.add(url.href)
		removeAfterLoad(freshLink, link)
	}
})();
import{r as e}from"./rolldown-runtime.js?v=1796111368028";import{Br as t,En as n,Gn as r,Hn as i,Jn as a,Ln as o,Mn as s,Mr as c,S as l,Zn as u,gr as d,n as f,p,ti as m,ur as h,wr as g}from"./vendor-utils.js?v=1796111368028";import{Pt as _}from"./vendor-naive.js?v=1796111368028";import{Xf as v}from"./app.js?v=1796111368028";import{A as y,C as b,F as x,I as S,L as C,P as w,R as T,S as E,T as D,V as O,_ as k,b as A,f as j,g as M,h as N,m as P,p as F,v as I,x as L,y as R}from"./vendor-charts.js?v=1796111368028";O([L,D,k,b,P,N,I,x,T,F,j]);var z=C;o(),d(),t();var B=s({__name:`index`,props:{width:{type:[Number,String],default:`100%`},height:{type:[Number,String],default:`200px`},dataZoom:{type:Boolean,default:!1},option:{type:Object,required:!0}},setup(e,{expose:t}){let o=e,s=g(null),d=null;function f(){s.value!==null&&(d=z.getInstanceByDom(s.value),d==null&&(d=z.init(s.value)),d.setOption(o.option,!0))}function p(){var e;s.value!==null&&((e=z.getInstanceByDom(s.value))==null||e.resize())}h(()=>o.option,e=>{e&&i(()=>{f()})},{immediate:!0,deep:!0});let v=l(p,300,{maxWait:800});return a(()=>{f(),window.addEventListener(`resize`,v)}),r(()=>{var e;s.value&&((e=z.getInstanceByDom(s.value))==null||e.dispose(),window.removeEventListener(`resize`,v))}),t({getChart:()=>d}),(t,r)=>(u(),n(`div`,{ref_key:`chartRef`,ref:s,style:m({width:c(_)(e.width),height:c(_)(e.height)})},null,4))}}),V=e({default:()=>H}),H=B;O([L,D,k,b,P,N,I,E,S,T,F,j]);var U=C;o(),d(),t();var W=s({__name:`index`,props:{width:{type:[Number,String],default:`100%`},height:{type:[Number,String],default:`200px`},dataZoom:{type:Boolean,default:!1},option:{type:Object,required:!0}},setup(e,{expose:t}){let o=e,s=g(null);function d(){if(s.value===null)return;let e=U.getInstanceByDom(s.value);e==null&&(e=U.init(s.value)),e.setOption(o.option,!0),requestAnimationFrame(()=>e.resize())}function f(){var e;s.value!==null&&((e=U.getInstanceByDom(s.value))==null||e.resize())}h(()=>o.option,e=>{e&&i(()=>{d()})},{immediate:!0,deep:!0});let v=l(f,80,{maxWait:240});return p(s,()=>{v()}),a(()=>{i(()=>{d(),window.addEventListener(`resize`,v)})}),r(()=>{var e;s.value&&((e=U.getInstanceByDom(s.value))==null||e.dispose(),window.removeEventListener(`resize`,v))}),t({resize:f,getChart:()=>U.getInstanceByDom(s.value)}),(t,r)=>(u(),n(`div`,{ref_key:`chartRef`,ref:s,class:`bt-line-chart`,style:m({width:c(_)(e.width),height:c(_)(e.height)})},null,4))}}),G=e({default:()=>K}),K=v(W,[[`__scopeId`,`data-v-5c2a7912`]]);O([A,L,D,k,b,P,N,I,M,y,T,F,j,R]);var q=C;o(),d(),t();var J=s({__name:`index`,props:{width:{type:[Number,String],default:`100%`},height:{type:[Number,String],default:`200px`},dataZoom:{type:Boolean,default:!1},option:{type:Object,required:!0}},setup(e,{expose:t}){let o=e,s=g(null),d=!0;async function v(){if(d){let{data:e}=await f.get(`/static/vite/data/world.json`);q.registerMap(`world`,e),d=!1}if(s.value===null)return;let e=q.getInstanceByDom(s.value);e==null&&(e=q.init(s.value)),e.setOption(o.option,!0),requestAnimationFrame(()=>e.resize())}function y(){var e;s.value!==null&&((e=q.getInstanceByDom(s.value))==null||e.resize())}h(()=>o.option,e=>{e&&i(()=>{v()})},{immediate:!0,deep:!0});let b=l(y,80,{maxWait:240});return p(s,()=>{b()}),a(async()=>{window.addEventListener(`resize`,b)}),r(()=>{var e;s.value&&((e=q.getInstanceByDom(s.value))==null||e.dispose(),window.removeEventListener(`resize`,b))}),t({resize:y}),(t,r)=>(u(),n(`div`,{ref_key:`chartRef`,ref:s,class:`bt-map-chart`,style:m({width:c(_)(e.width),height:c(_)(e.height)})},null,4))}}),Y=e({default:()=>X}),X=v(J,[[`__scopeId`,`data-v-20d31f7d`]]);O([A,L,D,k,b,P,N,I,w,T,F,j]);var Z=C;o(),d(),t();var Q=s({__name:`index`,props:{width:{type:[Number,String],default:`100%`},height:{type:[Number,String],default:`200px`},dataZoom:{type:Boolean,default:!1},option:{type:Object,required:!0}},setup(e){let t=e,o=g(null);function s(){if(o.value===null)return;let e=Z.getInstanceByDom(o.value);e==null&&(e=Z.init(o.value)),e.setOption(t.option,!0)}function d(){var e;o.value!==null&&((e=Z.getInstanceByDom(o.value))==null||e.resize())}h(()=>t.option,e=>{e&&i(()=>{s()})},{immediate:!0,deep:!0});let f=l(d,300,{maxWait:800});return a(()=>{i(()=>{s(),window.addEventListener(`resize`,f)})}),r(()=>{var e;o.value&&((e=Z.getInstanceByDom(o.value))==null||e.dispose(),window.removeEventListener(`resize`,f))}),(t,r)=>(u(),n(`div`,{ref_key:`chartRef`,ref:o,style:m({width:c(_)(e.width),height:c(_)(e.height)})},null,4))}}),$=e({default:()=>ee}),ee=Q;export{V as a,G as i,Y as n,q as r,$ as t};