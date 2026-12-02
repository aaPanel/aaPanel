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
import{En as e,Gn as t,Hn as n,Jn as r,Ln as i,Mn as a,S as o,Zn as s,gr as c,ur as l,wr as u}from"./vendor-utils.js?v=1796111368028";import{l as d}from"./vendor-vue.js?v=1796111368028";import{Xf as f}from"./app.js?v=1796111368028";import{Ud as p}from"./app-shared.js?v=1796111368028";import{a as m,i as h,n as g,r as _,t as v}from"./vendor-terminal.js?v=1796111368028";i(),c();var y=m(),b=h(),x=_(),S=g(),C=v(),w=a({__name:`index`,props:{url:{default:`/ws_model`},id:{},data:{default:()=>[]}},emits:[`message`],setup(i,{emit:a}){let c=i,l=a,{t:f}=d(),{ws:m,status:h,send:g,close:_}=p(c.url,{verifyData:c.id?{id:c.id}:{},onMessage:(e,t)=>{let n=t.data;l(`message`,n),n.indexOf(`Authentication timeout.`)>-1&&(T.value=!0),(n.indexOf(`@127.0.0.1:`)!=-1||n.indexOf(`@localhost:`)!=-1)&&n.indexOf(`Authentication failed`)!=-1?(_(),M()):(n==`\\r\\nlogout\\r\\n`||n==`logout\\r\\n`||n==`\r
logout\r
`||n==`logout\r
`||n.search(/logout[\r\n]+$/)>-1)&&(v.write(`\r`+f(`Component.Terminal.index_1`)+`\r`),M(),_())}}),v,w,T=u(!1),E=u(null),D=()=>{v=new y.Terminal({cursorBlink:!0,fontSize:14,fontFamily:`Monaco, Menlo, Consolas, 'Courier New', monospace`,theme:{background:`#333`,foreground:`#ececec`}}),w=new b.FitAddon,O(),k(),P(),I()},O=()=>{let e=m.value;e&&(v.loadAddon(w),v.loadAddon(new C.CanvasAddon),v.loadAddon(new S.WebLinksAddon),v.loadAddon(new x.AttachAddon(e)))},k=()=>{E.value&&v.open(E.value)},A=!1,j=()=>{A=!0},M=()=>{A=!1},N=()=>{let{data:e}=c;e.forEach(e=>{g(e)})},P=()=>{N(),v.focus(),v.onData(e=>{let t=m.value;e===`\r`&&T.value&&(T.value=!1,v.write(`\r
`),F()),t===null&&e===`\r`&&!A&&(j(),v.write(`\r
`+f(`Component.Terminal.index_2`)+`\r
`),F())})},F=()=>{P();let e=m.value;e&&v.loadAddon(new x.AttachAddon(e))},I=()=>{n(()=>{if(w.fit(),h.value!==`CLOSED`){let{cols:e,rows:t}=v;g({cols:e,rows:t,resize:1})}})},L=!0,R=new ResizeObserver(()=>{o(()=>{L?L=!1:I()},200)()}),z=()=>{let e=E.value;e&&R.observe(e)};return r(()=>{D(),z()}),t(()=>{_(),R==null||R.disconnect(),v==null||v.dispose()}),(t,n)=>(s(),e(`div`,{ref_key:`terminalRef`,ref:E,class:`w-full h-full`},null,512))}});i(),c();var T=f(a({__name:`index`,props:{data:{},url:{}},emits:[`success`],setup(i,{expose:a,emit:c}){let{t:f}=d(),m=i,{data:h}=m,g=c,{ws:_,status:v,send:w,open:T,close:E}=p(m.url,{get verifyData(){return{...h}},onMessage:(e,t)=>{let n=t.data;if(n.indexOf(`Authentication timeout.`)>-1)k.value=!0;else if(n==`\\r\\nlogout\\r\\n`||n==`logout\\r\\n`||n==`\r
logout\r
`||n==`logout\r
`||n.search(/logout[\r\n]+$/)>-1){D.write(`\r`+f(`Component.Terminal.index_1`)+`\r`),L(),E();return}}}),D,O,k=u(!1),A=u(null),j=()=>{D=new y.Terminal({cursorBlink:!0,fontSize:14,fontFamily:`Monaco, Menlo, Consolas, 'Courier New', monospace`,theme:{background:`#333`,foreground:`#ececec`}}),O=new b.FitAddon,N(),P(),R(),B()},M=null,N=()=>{let e=_.value;e&&(D.loadAddon(O),D.loadAddon(new C.CanvasAddon),D.loadAddon(new S.WebLinksAddon),M=new x.AttachAddon(e),D.loadAddon(M),setTimeout(()=>{O.fit()},100))};l([_,v],([e,t])=>{t===`CLOSED`&&e?(D.write(`\r
`+f(`Component.Terminal.index_2`)+`\r
`),setTimeout(()=>{T()},500)):t===`OPEN`&&e&&(M&&M.dispose(),M=new x.AttachAddon(e),D.loadAddon(M),setTimeout(()=>{O.fit();let{cols:e,rows:t}=D;w({cols:e,rows:t,resize:1}),g(`success`)},100))},{immediate:!1});let P=()=>{A.value&&D.open(A.value)},F=!1,I=()=>{F=!0},L=()=>{F=!1},R=()=>{D.focus(),D.onData(e=>{let t=_.value;e===`\r`&&k.value&&(k.value=!1,D.write(`\r
`),z()),t===void 0&&e===`\r`&&!F&&(I(),D.write(`\r
`+f(`Component.Terminal.index_2`)+`\r
`),z())})},z=()=>{T(),R();let e=_.value;e&&D.loadAddon(new x.AttachAddon(e))},B=()=>{n(()=>{if(O.fit(),v.value!==`CLOSED`){let{cols:e,rows:t}=D;w({cols:e,rows:t,resize:1})}})},V=!0,H=new ResizeObserver(()=>{o(()=>{V?V=!1:B()},200)()}),U=()=>{let e=A.value;e&&H.observe(e)};return a({send:w}),r(async()=>{j(),U()}),t(()=>{H==null||H.disconnect(),E(),D==null||D.dispose()}),(t,n)=>(s(),e(`div`,{ref_key:`terminalRef`,ref:A,class:`w-full h-full`},null,512))}}),[[`__scopeId`,`data-v-bbac929c`]]);export{w as n,T as t};