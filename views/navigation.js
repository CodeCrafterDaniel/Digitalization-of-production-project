// The scroll container belongs to Streamlit. Store offsets in this tab only.
export default function ({data, setTriggerValue}) {
    const main = document.querySelector('[data-testid="stMain"]')
    if (!main) return
    const nav = window.passportNav ??= {offsets: new Map(), routes: new Map()}
    nav.trigger = setTriggerValue
    if (!nav.token) {
        history.scrollRestoration = "manual"
        window.addEventListener("popstate", event => {
            const token = event.state?.passportVisit
            if (nav.offsets.has(token) && token !== nav.token) nav.trigger("visit", token)
        })
        main.addEventListener("scroll", () => {
            if (!nav.restoring && !nav.frozen) nav.offsets.set(nav.token, main.scrollTop)
        }, {passive: true})
        // Don't overwrite the old position while Streamlit removes the outgoing page.
        document.addEventListener("click", event => {
            if (event.target.closest("button")) {
                nav.frozen = true
                clearTimeout(nav.timer)
                nav.timer = setTimeout(() => nav.frozen = false, 2500)
            }
        }, true)
        for (const name of ["wheel", "touchstart", "keydown", "pointerdown"]) {
            document.addEventListener(name, () => {
                nav.frozen = false
                nav.restoring = false
            }, {passive: true, capture: true})
        }
    }
    const {token, route, restore, limit} = data
    nav.frozen = false
    if (nav.token === token) {
        if (data.reveal) requestAnimationFrame(() => {
            if (nav.token !== token) return
            const detail = main.querySelector(".st-key-repair-orders, .st-key-materials-orders, .st-key-forecast-selection, .st-key-quality-batches, .st-key-matrix-detail")
            if (!detail) return
            const bottom = detail.getBoundingClientRect().top + 260
            const delta = bottom - main.getBoundingClientRect().bottom
            if (delta > 0) main.scrollBy({top: delta,
                behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"})
        })
        return
    }
    if (history.state?.passportVisit !== token) {
        const method = nav.token ? "pushState" : "replaceState"
        history[method]({...history.state, passportVisit: token}, "")
    }
    const target = nav.offsets.get(token) ?? (restore && nav.offsets.get(nav.routes.get(route))) ?? 0
    nav.token = token
    nav.routes.set(route, token)
    nav.offsets.set(token, Number(target))
    if (nav.offsets.size > limit) nav.offsets.delete(nav.offsets.keys().next().value)
    nav.restoring = true
    let frames = 0
    function position() {
        if (nav.token !== token || !nav.restoring) return
        main.scrollTo({top: Number(target), behavior: "instant"})
        // Charts and tables can acquire their final height after the first paint.
        if (++frames < 45 && (frames < 3 || Math.abs(main.scrollTop - target) > 1)) {
            requestAnimationFrame(position)
        } else {
            nav.restoring = false
            main.querySelector("h1")?.focus({preventScroll: true})
        }
    }
    requestAnimationFrame(position)
}
