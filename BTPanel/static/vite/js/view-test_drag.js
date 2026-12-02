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
import{r as e}from"./rolldown-runtime.js?v=1796111368028";import{An as t,Br as n,Cn as r,En as i,Ln as a,Mn as o,Mr as s,Zn as c,gr as l,ii as u}from"./vendor-utils.js?v=1796111368028";import{c as d,l as f,s as p,t as m,u as h}from"./view-mail.js?v=1796111368028";a(),l(),n();var g={class:`p-40px`},_=o({__name:`index`,setup(e){return(e,n)=>(c(),i(`div`,g,[r(`div`,null,` columns_source:`+u(s(f)),1),r(`div`,null,` column_map:`+u(s(d)),1),r(`div`,null,` cell_map:`+u(s(p)),1),r(`div`,null,` comp_map:`+u(s(h)),1),t(m)]))}}),v=e({default:()=>y}),y=_;export{v as t};