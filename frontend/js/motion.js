/**
 * motion.js — hiệu ứng chuyển động nhẹ cho landing page và trang chủ.
 * - Reveal khi cuộn (IntersectionObserver)
 * - Đếm số liệu (data-count)
 * - Thanh tiến trình cuộn
 * - Header đổi bóng khi cuộn
 * Tôn trọng prefers-reduced-motion.
 */
(function () {
    const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    /* Thanh tiến trình cuộn */
    const progress = document.createElement("div");
    progress.className = "scroll-progress";
    progress.setAttribute("aria-hidden", "true");
    document.body.appendChild(progress);

    let ticking = false;
    function onScroll() {
        if (ticking) return;
        ticking = true;
        window.requestAnimationFrame(() => {
            const max = document.documentElement.scrollHeight - window.innerHeight;
            const ratio = max > 0 ? Math.min(1, window.scrollY / max) : 0;
            progress.style.width = `${ratio * 100}%`;

            document.querySelectorAll(".header, .home-header").forEach((el) => {
                el.classList.toggle("is-scrolled", window.scrollY > 12);
            });
            ticking = false;
        });
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();

    /* Reveal khi cuộn */
    const revealEls = Array.from(document.querySelectorAll("[data-reveal]"));
    if (prefersReduced || !("IntersectionObserver" in window)) {
        revealEls.forEach((el) => el.classList.add("is-visible"));
    } else {
        const revealObserver = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (!entry.isIntersecting) return;
                    entry.target.classList.add("is-visible");
                    revealObserver.unobserve(entry.target);
                });
            },
            { threshold: 0.12, rootMargin: "0px 0px -40px 0px" }
        );
        revealEls.forEach((el) => revealObserver.observe(el));
    }

    /* Đếm số liệu */
    const counters = Array.from(document.querySelectorAll("[data-count]"));
    function runCounter(el) {
        const target = parseFloat(el.dataset.count || "0");
        const decimals = parseInt(el.dataset.decimals || "0", 10);
        const suffix = el.dataset.suffix || "";
        if (prefersReduced || !Number.isFinite(target)) {
            el.textContent = `${target.toFixed(decimals)}${suffix}`;
            return;
        }
        const duration = 1200;
        const start = performance.now();
        function frame(now) {
            const p = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - p, 3);
            el.textContent = `${(target * eased).toFixed(decimals)}${suffix}`;
            if (p < 1) window.requestAnimationFrame(frame);
        }
        window.requestAnimationFrame(frame);
    }

    if (!("IntersectionObserver" in window)) {
        counters.forEach(runCounter);
    } else {
        const counterObserver = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (!entry.isIntersecting) return;
                    runCounter(entry.target);
                    counterObserver.unobserve(entry.target);
                });
            },
            { threshold: 0.6 }
        );
        counters.forEach((el) => counterObserver.observe(el));
    }

    /* Parallax nhẹ theo con trỏ cho vector ẩm thực */
    if (!prefersReduced) {
        const parallaxTargets = Array.from(
            document.querySelectorAll(".hero, .home-hero, .booking-hero-header, .has-culinary-ambient")
        );
        if (parallaxTargets.length) {
            let pRaf = 0;
            let lastX = 0;
            let lastY = 0;
            window.addEventListener(
                "mousemove",
                (event) => {
                    lastX = (event.clientX / window.innerWidth - 0.5) * 16;
                    lastY = (event.clientY / window.innerHeight - 0.5) * 14;
                    if (pRaf) return;
                    pRaf = window.requestAnimationFrame(() => {
                        parallaxTargets.forEach((el) => {
                            el.style.setProperty("--mx", `${lastX.toFixed(1)}px`);
                            el.style.setProperty("--my", `${lastY.toFixed(1)}px`);
                        });
                        pRaf = 0;
                    });
                },
                { passive: true }
            );
        }
    }
})();
