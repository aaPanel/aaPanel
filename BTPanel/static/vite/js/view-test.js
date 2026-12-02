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
const __vite__mapDeps=(i,m=__vite__mapDeps,d=(m.f||(m.f=["js/feature-FileEditor.js?v=1796111368028","js/rolldown-runtime.js?v=1796111368028","js/vendor-utils.js?v=1796111368028","js/vendor-vue.js?v=1796111368028","js/vendor-naive.js?v=1796111368028","js/vendor.js?v=1796111368028","css/vendor.css?v=1796111368028","js/app.js?v=1796111368028","js/vendor-pdf.js?v=1796111368028","js/vendor-polyfills.js?v=1796111368028","js/app-icons.js?v=1796111368028","css/app.css?v=1796111368028","js/app-components.js?v=1796111368028","js/app-base.js?v=1796111368028","js/vendor-code-highlight.js?v=1796111368028","css/vendor-code-highlight.css?v=1796111368028","css/app-base.css?v=1796111368028","js/vendor-pay.js?v=1796111368028","css/app-components.css?v=1796111368028","js/app-shared.js?v=1796111368028","js/app-modal-ui.js?v=1796111368028","js/vendor-crypto.js?v=1796111368028","css/app-shared.css?v=1796111368028","js/vendor-ace.js?v=1796111368028","css/vendor-ace.css?v=1796111368028","js/feature-EmailEditor.js?v=1796111368028","js/vendor-interaction.js?v=1796111368028","js/vendor-wangeditor.js?v=1796111368028","css/vendor-wangeditor.css?v=1796111368028","css/feature-EmailEditor.css?v=1796111368028","css/feature-FileEditor.css?v=1796111368028"])))=>i.map(i=>d[i]);
import{r as e}from"./rolldown-runtime.js?v=1796111368028";import{An as t,En as n,Ln as r,Mn as i,Zn as a,fr as o,jn as s,kn as c}from"./vendor-utils.js?v=1796111368028";import{yt as l}from"./vendor-naive.js?v=1796111368028";import{Wf as u}from"./app.js?v=1796111368028";import{a as d,i as f}from"./vendor-pdf.js?v=1796111368028";r(),d();var p=i({__name:`index`,setup(e){let r=()=>{u({width:1430,height:744,bgColor:`transparent`,hideClose:!0,component:s(()=>f(()=>import(`./feature-FileEditor.js?v=1796111368028`).then(e=>e.t),__vite__mapDeps([0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30])))})},i=()=>{r()},d=()=>{};return(e,r)=>{let s=l;return a(),n(`div`,null,[t(s,{onClick:i},{default:o(()=>[...r[0]||(r[0]=[c(`测试`,-1)])]),_:1}),t(s,{onClick:d},{default:o(()=>[...r[1]||(r[1]=[c(`消息`,-1)])]),_:1})])}}}),m=e({default:()=>h}),h=p;export{m as t};