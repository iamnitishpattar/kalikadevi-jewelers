(function () {
    const T = window.T || {};
    const LANG = window.APP_LANG || "en";

    function esc(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtINR(n) {
        return "₹" + Math.round(Number(n || 0)).toLocaleString("en-IN");
    }

    // 1. Dark / Light Mode Toggle (defaults to dark-mode matching westsideelectricalnw.com)
    const savedTheme = localStorage.getItem("kj_theme");
    if (savedTheme === "light") {
        document.body.classList.remove("dark-mode");
    } else {
        document.body.classList.add("dark-mode");
    }

    document.querySelectorAll(".dark-mode-button").forEach((btn) => {
        btn.addEventListener("click", () => {
            document.body.classList.toggle("dark-mode");
            const isDark = document.body.classList.contains("dark-mode");
            localStorage.setItem("kj_theme", isDark ? "dark" : "light");
        });
    });

    // 2. Mobile Drawer Navigation
    const menuBtn = document.getElementById("menu-button");
    const navMenu = document.getElementById("navbar-menu");
    if (menuBtn && navMenu) {
        menuBtn.addEventListener("click", () => {
            menuBtn.classList.toggle("is-active");
            navMenu.classList.toggle("open");
        });
        navMenu.querySelectorAll("a").forEach((a) => {
            a.addEventListener("click", () => {
                menuBtn.classList.remove("is-active");
                navMenu.classList.remove("open");
            });
        });
    }

    // 3. Live Gold & Silver Rate Refresh
    const refreshBtn = document.getElementById("refresh-rates-btn");
    if (refreshBtn) {
        refreshBtn.addEventListener("click", async () => {
            refreshBtn.disabled = true;
            try {
                const res = await fetch("/api/rates/refresh", { method: "POST" });
                const data = await res.json();
                if (data.rates) {
                    const r = data.rates;
                    const perG = T.rate_per_g || "/g";
                    const el24 = document.getElementById("rate-24k");
                    const el24g = document.getElementById("rate-24k-g");
                    const el22 = document.getElementById("rate-22k");
                    const el22g = document.getElementById("rate-22k-g");
                    const el18 = document.getElementById("rate-18k");
                    const el18g = document.getElementById("rate-18k-g");
                    const elAg = document.getElementById("rate-silver");
                    const elAgg = document.getElementById("rate-silver-g");
                    const elSrc = document.getElementById("rate-source-text");
                    if (el24) el24.textContent = fmtINR(r.gold_24k_10g);
                    if (el24g) el24g.textContent = `(${fmtINR(r.gold_24k_10g / 10)}${perG})`;
                    if (el22) el22.textContent = fmtINR(r.gold_22k_10g);
                    if (el22g) el22g.textContent = `(${fmtINR(r.gold_22k_10g / 10)}${perG})`;
                    if (el18) el18.textContent = fmtINR(r.gold_18k_10g);
                    if (el18g) el18g.textContent = `(${fmtINR(r.gold_18k_10g / 10)}${perG})`;
                    if (elAg) elAg.textContent = fmtINR(r.silver_1kg);
                    if (elAgg) elAgg.textContent = `(${fmtINR(r.silver_1kg / 1000)}${perG})`;
                    if (elSrc) elSrc.textContent = `${r.source} • ${T.rate_updated || "Updated:"} ${r.updated_at}`;
                    await reloadCatalog();
                }
            } catch (err) {
                console.error(err);
            } finally {
                refreshBtn.disabled = false;
            }
        });
    }

    // 4. Catalog Filtering
    let currentCat = "all";
    const searchInput = document.getElementById("catalog-search");
    const metalSelect = document.getElementById("catalog-metal");
    const availSelect = document.getElementById("catalog-availability");
    const sortSelect = document.getElementById("catalog-sort");
    const productGrid = document.getElementById("product-grid");

    async function reloadCatalog() {
        if (!productGrid) return;
        const q = searchInput ? searchInput.value.trim() : "";
        const metal = metalSelect ? metalSelect.value : "all";
        const stockStatus = availSelect ? availSelect.value : "all";
        const sortBy = sortSelect ? sortSelect.value : "featured";
        const params = new URLSearchParams({
            category: currentCat,
            metal: metal,
            stock_status: stockStatus,
            sort: sortBy,
            q: q,
            lang: LANG,
        });
        const res = await fetch("/api/products?" + params.toString());
        const data = await res.json();
        const items = data.products || [];
        if (items.length === 0) {
            const msg = LANG === "kn" ? "ಯಾವುದೇ ಆಭರಣ ಕಂಡುಬಂದಿಲ್ಲ." : "No ornaments matched your filter.";
            const resetAllBtn =
                currentCat !== "all" && q
                    ? `<button type="button" id="catalog-search-all-cats" class="button-solid" style="margin:0.6em auto 0; display:inline-block;">${LANG === "kn" ? "ಎಲ್ಲಾ ಆಭರಣಗಳಲ್ಲಿ ಹುಡುಕಿ" : "Search across All Ornaments"}</button>`
                    : `<button type="button" id="catalog-reset-filters" class="button-outline-red" style="margin:0.6em auto 0; display:inline-block;">${LANG === "kn" ? "ಫಿಲ್ಟರ್ ತೆರವುಗೊಳಿಸಿ" : "Reset Filters"}</button>`;
            productGrid.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:1.2em 0;"><p style="margin:0 0 0.4em;">${msg}</p>${resetAllBtn}</div>`;
            const allCatsBtn = document.getElementById("catalog-search-all-cats");
            if (allCatsBtn) {
                allCatsBtn.addEventListener("click", () => {
                    currentCat = "all";
                    document.querySelectorAll("#category-tabs .cat-tab").forEach((t) => {
                        t.classList.toggle("active", t.dataset.cat === "all");
                    });
                    reloadCatalog();
                });
            }
            const resetBtn = document.getElementById("catalog-reset-filters");
            if (resetBtn) {
                resetBtn.addEventListener("click", () => {
                    currentCat = "all";
                    if (searchInput) searchInput.value = "";
                    if (searchClearBtn) searchClearBtn.hidden = true;
                    if (metalSelect) metalSelect.value = "all";
                    if (availSelect) availSelect.value = "all";
                    if (sortSelect) sortSelect.value = "featured";
                    document.querySelectorAll("#category-tabs .cat-tab").forEach((t) => {
                        t.classList.toggle("active", t.dataset.cat === "all");
                    });
                    reloadCatalog();
                });
            }
            return;
        }
        const stockLabels = T.stock_labels || {
            in_stock: "In Stock",
            made_to_order: "Made to Order",
            out_of_stock: "Out of Stock",
            sample_design: "Sample Design",
        };
        productGrid.innerHTML = items
            .map((p) => {
                const name = LANG === "kn" ? p.name_kn : p.name_en;
                const desc = LANG === "kn" ? p.desc_kn : p.desc_en;
                const st = p.stock_status || "in_stock";
                const stockText = stockLabels[st] || st;
                const isOutOfStock = st === "out_of_stock";
                const isWished = !!p.in_wishlist;
                const slugPath = p.slug ? `/product/${encodeURIComponent(p.slug)}` : "#order-catalog";
                const isCompared = compareItems.some((c) => String(c.id) === String(p.id));
                return `
                <div class="product-card" data-id="${p.id}" data-stock="${esc(st)}">
                    <div class="product-img-wrap">
                        <span class="metal-badge">${esc(p.metal)}</span>
                        <span class="stock-pill stock-${esc(st)}">${esc(stockText)}</span>
                        <a href="${slugPath}" class="product-img-link">
                            <img loading="lazy" src="${esc(p.image_url)}" alt="${esc(name)}">
                        </a>
                    </div>
                    <div class="product-body">
                        <h3><a href="${slugPath}" class="product-title-link">${esc(name)}</a></h3>
                        <p class="product-desc">${esc(desc)}</p>
                        <a class="product-detail-link" href="${slugPath}">${esc(T.view_details || "View Details")} &rarr;</a>
                        <div class="card-tool-row">
                            <button type="button" class="card-tool-btn wishlist-btn ${isWished ? "active" : ""}" data-id="${p.id}" aria-pressed="${isWished ? "true" : "false"}">
                                <span>${isWished ? "♥" : "♡"}</span>
                                <span>${esc(isWished ? (T.wish_saved || "Saved") : (T.wish_save || "Save"))}</span>
                            </button>
                            <button type="button" class="card-tool-btn compare-btn ${isCompared ? "active" : ""}"
                                data-id="${p.id}"
                                data-slug="${esc(p.slug || "")}"
                                data-name="${esc(name)}"
                                data-metal="${esc(p.metal)}"
                                data-weight="${p.weight_grams}"
                                data-net="${p.net_weight_grams || ""}"
                                data-making="${p.making_charge}"
                                data-stock="${esc(stockText)}"
                                data-huid="${esc(p.huid_code || "")}"
                                data-price="${p.estimated_total}">
                                <span>⇄</span> <span>${esc(isCompared ? (T.compare_active || "Comparing") : (T.compare_btn || "Compare"))}</span>
                            </button>
                        </div>
                        <div class="product-footer">
                            <div class="price-breakdown">
                                <div class="price-row"><span>${esc(T.weight_label)}</span><span>${p.weight_grams} g</span></div>
                                <div class="price-row"><span>${esc(T.metal_val_label)}</span><span>${fmtINR(p.metal_value)}</span></div>
                                <div class="price-row"><span>${esc(T.making_label)}</span><span>${fmtINR(p.making_charge)}</span></div>
                                <div class="price-row price-total"><span>${esc(T.est_total_label)}</span><span>${fmtINR(p.estimated_total)}</span></div>
                            </div>
                            <div class="product-actions">
                                <button type="button" class="button-solid add-cart-btn"
                                    ${isOutOfStock ? "disabled" : ""}
                                    data-id="${p.id}"
                                    data-name="${esc(name)}"
                                    data-metal="${esc(p.metal)}"
                                    data-weight="${p.weight_grams}"
                                    data-price="${p.estimated_total}">
                                    ${esc(isOutOfStock ? stockText : T.add_to_cart)}
                                </button>
                                ${window.IS_LOGGED_IN
                                    ? `<a class="button-outline-red" href="${esc(p.wa_order_url || 'https://wa.me/919980084378')}" target="_blank" rel="noopener">${LANG === "kn" ? "WhatsApp ನಲ್ಲಿ ಆರ್ಡರ್ ಮಾಡಿ" : "Order on WhatsApp"}</a>`
                                    : `<a class="button-outline-red" href="/login?next=/#order-catalog">${esc(T.auth_login_to_order || "Login to Order")}</a>`}
                            </div>
                        </div>
                    </div>
                </div>`;
            })
            .join("");
        bindAddToCartButtons();
        bindCardTools();
    }

    document.querySelectorAll("#category-tabs .cat-tab").forEach((tab) => {
        tab.addEventListener("click", () => {
            document.querySelectorAll("#category-tabs .cat-tab").forEach((t) => t.classList.remove("active"));
            tab.classList.add("active");
            currentCat = tab.dataset.cat;
            reloadCatalog();
        });
    });

    document.querySelectorAll(".grid-cat-link").forEach((tile) => {
        tile.addEventListener("click", (e) => {
            const targetCat = tile.dataset.catJump;
            if (!targetCat) return;
            const matchTab = document.querySelector(`#category-tabs .cat-tab[data-cat="${targetCat}"]`);
            if (matchTab) {
                e.preventDefault();
                document.querySelectorAll("#category-tabs .cat-tab").forEach((t) => t.classList.remove("active"));
                matchTab.classList.add("active");
                currentCat = targetCat;
                reloadCatalog();
                const sec = document.getElementById("order-catalog");
                if (sec) sec.scrollIntoView({ behavior: "smooth" });
            }
        });
    });

    const searchForm = document.getElementById("catalog-search-form");
    const searchClearBtn = document.getElementById("catalog-search-clear");
    let searchDebounceTimer = null;
    if (searchForm) {
        searchForm.addEventListener("submit", (e) => {
            e.preventDefault();
            clearTimeout(searchDebounceTimer);
            reloadCatalog();
        });
    }
    if (searchInput) {
        searchInput.addEventListener("input", () => {
            if (searchClearBtn) searchClearBtn.hidden = !searchInput.value;
            clearTimeout(searchDebounceTimer);
            searchDebounceTimer = setTimeout(() => reloadCatalog(), 250);
        });
    }
    if (searchClearBtn && searchInput) {
        searchClearBtn.addEventListener("click", () => {
            searchInput.value = "";
            searchClearBtn.hidden = true;
            reloadCatalog();
            searchInput.focus();
        });
    }
    if (metalSelect) metalSelect.addEventListener("change", () => reloadCatalog());
    if (availSelect) availSelect.addEventListener("change", () => reloadCatalog());
    if (sortSelect) sortSelect.addEventListener("change", () => reloadCatalog());

    // 5. Cart State & Checkout
    function getCart() {
        try {
            return JSON.parse(localStorage.getItem("kj_cart") || "[]");
        } catch {
            return [];
        }
    }

    function saveCart(cart) {
        localStorage.setItem("kj_cart", JSON.stringify(cart));
        renderCart();
    }

    const floatingCartBar = document.getElementById("floating-cart-bar");
    const floatingCartCount = document.getElementById("floating-cart-count");
    const floatingCartTotal = document.getElementById("floating-cart-total");
    const clearCartBtn = document.getElementById("clear-cart-btn");
    const cartSectionEl = document.getElementById("cart-section");
    let isCartSectionVisible = false;

    function syncFloatingCartBar(totalQty, grandTotal) {
        if (!floatingCartBar) return;
        if (floatingCartCount) floatingCartCount.textContent = String(totalQty);
        if (floatingCartTotal) floatingCartTotal.textContent = fmtINR(grandTotal);
        floatingCartBar.hidden = totalQty <= 0 || isCartSectionVisible;
    }

    if (floatingCartBar && cartSectionEl && "IntersectionObserver" in window) {
        const cartObs = new IntersectionObserver(
            (entries) => {
                isCartSectionVisible = entries.some((en) => en.isIntersecting);
                const c = getCart();
                const qty = c.reduce((acc, i) => acc + Number(i.quantity || 0), 0);
                const tot = c.reduce((acc, i) => acc + Number(i.price || 0) * Number(i.quantity || 0), 0);
                syncFloatingCartBar(qty, tot);
            },
            { threshold: 0.1 }
        );
        cartObs.observe(cartSectionEl);
    }

    if (clearCartBtn) {
        clearCartBtn.addEventListener("click", () => saveCart([]));
    }

    function renderCart() {
        const cart = getCart();
        const navCount = document.getElementById("nav-cart-count");
        const totalQty = cart.reduce((acc, i) => acc + Number(i.quantity || 0), 0);
        const computedTotal = cart.reduce((acc, i) => acc + Number(i.price || 0) * Number(i.quantity || 0), 0);
        if (navCount) navCount.textContent = String(totalQty);
        const appCartBadge = document.getElementById("app-cart-badge");
        if (appCartBadge) {
            appCartBadge.textContent = String(totalQty);
            appCartBadge.hidden = totalQty <= 0;
        }
        if (clearCartBtn) clearCartBtn.hidden = cart.length === 0;
        syncFloatingCartBar(totalQty, computedTotal);

        const box = document.getElementById("cart-items-box");
        const totalRow = document.getElementById("cart-total-row");
        const totalVal = document.getElementById("cart-total-val");
        if (!box) return;

        if (cart.length === 0) {
            box.innerHTML = `<p>${esc(T.cart_empty || "Your cart is empty.")}</p>`;
            if (totalRow) totalRow.style.display = "none";
            return;
        }

        let grandTotal = 0;
        box.innerHTML = cart
            .map((item, idx) => {
                const sub = Number(item.price) * Number(item.quantity);
                grandTotal += sub;
                return `
                <div class="cart-item-row">
                    <div>
                        <strong>${esc(item.name)}</strong><br>
                        <small>${esc(item.metal)} • ${item.weight}g • ${fmtINR(item.price)}</small>
                    </div>
                    <div style="display:flex; align-items:center; gap:0.45em;">
                        <button type="button" class="qty-btn" data-idx="${idx}" data-delta="-1" aria-label="Decrease quantity">-</button>
                        <span>${item.quantity}</span>
                        <button type="button" class="qty-btn" data-idx="${idx}" data-delta="1" aria-label="Increase quantity">+</button>
                        <strong style="min-width:4.5em; text-align:right;">${fmtINR(sub)}</strong>
                        <button type="button" class="qty-btn cart-remove-btn" data-remove="${idx}" aria-label="Remove item">&times;</button>
                    </div>
                </div>`;
            })
            .join("");

        if (totalRow) totalRow.style.display = "block";
        if (totalVal) totalVal.textContent = fmtINR(grandTotal);

        box.querySelectorAll(".qty-btn[data-delta]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const idx = Number(btn.dataset.idx);
                const delta = Number(btn.dataset.delta);
                const c = getCart();
                if (!c[idx]) return;
                c[idx].quantity += delta;
                if (c[idx].quantity <= 0) c.splice(idx, 1);
                saveCart(c);
            });
        });

        box.querySelectorAll(".cart-remove-btn[data-remove]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const idx = Number(btn.dataset.remove);
                const c = getCart();
                if (!c[idx]) return;
                c.splice(idx, 1);
                saveCart(c);
            });
        });
    }

    function bindAddToCartButtons() {
        document.querySelectorAll(".add-cart-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const cart = getCart();
                const id = Number(btn.dataset.id);
                const existing = cart.find((i) => i.product_id === id);
                if (existing) {
                    existing.quantity += 1;
                } else {
                    cart.push({
                        product_id: id,
                        name: btn.dataset.name,
                        metal: btn.dataset.metal,
                        weight: btn.dataset.weight,
                        price: Number(btn.dataset.price),
                        quantity: 1,
                    });
                }
                saveCart(cart);
                const prev = btn.textContent;
                btn.textContent = T.in_cart || "Added";
                setTimeout(() => (btn.textContent = prev), 900);
            });
        });
    }

    bindAddToCartButtons();
    renderCart();

    // Advance Payment Fields Visibility + 1-Tap UPI Number Copy
    const coPayment = document.getElementById("co-payment");
    if (coPayment) {
        const toggleAdv = () => {
            const show = coPayment.value === "advance_booking";
            document.querySelectorAll(".advance-only").forEach((el) => {
                el.style.display = show ? "flex" : "none";
            });
        };
        coPayment.addEventListener("change", toggleAdv);
        toggleAdv();
    }

    const copyUpiBtn = document.getElementById("copy-upi-btn");
    if (copyUpiBtn) {
        copyUpiBtn.addEventListener("click", async () => {
            const num = "9980084378";
            try {
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    await navigator.clipboard.writeText(num);
                } else {
                    const tmp = document.createElement("textarea");
                    tmp.value = num;
                    document.body.appendChild(tmp);
                    tmp.select();
                    document.execCommand("copy");
                    document.body.removeChild(tmp);
                }
                copyUpiBtn.textContent = copyUpiBtn.dataset.copied || "Copied!";
                setTimeout(() => {
                    copyUpiBtn.textContent = copyUpiBtn.dataset.copy || "Copy 9980084378";
                }, 1600);
            } catch (_) {}
        });
    }

    async function runWithSubmitGuard(form, resBox, task) {
        const submitBtn = form ? form.querySelector('button[type="submit"]') : null;
        const prevText = submitBtn ? submitBtn.textContent : "";
        if (submitBtn) {
            submitBtn.disabled = true;
            submitBtn.textContent = T.ux_submitting || "Submitting...";
        }
        try {
            await task();
        } catch (_) {
            if (resBox) {
                resBox.innerHTML = `<div class="alert-box">${LANG === "kn" ? "ನೆಟ್‌ವರ್ಕ್ ದೋಷ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ." : "Network error. Please check your connection and try again."}</div>`;
            }
        } finally {
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.textContent = prevText;
            }
        }
    }

    // Direct Cart -> WhatsApp Order (even without filling full checkout)
    const waCartBtn = document.getElementById("wa-cart-direct-btn");
    if (waCartBtn) {
        waCartBtn.addEventListener("click", () => {
            const cart = getCart();
            const resBox = document.getElementById("checkout-result");
            if (cart.length === 0) {
                resBox.innerHTML = `<div class="alert-box">${esc(T.cart_empty)}</div>`;
                return;
            }
            const nameVal = (document.getElementById("co-name")?.value || "").trim();
            const phoneVal = (document.getElementById("co-phone")?.value || "").trim();
            const villageVal = (document.getElementById("co-village")?.value || "").trim();
            const payVal = document.getElementById("co-payment")?.value === "advance_booking" ? "Booking with Advance" : "Pay at Shop";
            let total = 0;
            const lines = cart.map((i) => {
                const sub = Number(i.price) * Number(i.quantity);
                total += sub;
                return `• ${i.name} (${i.metal}, ${i.weight}g) × ${i.quantity} = ${fmtINR(sub)}`;
            }).join("\n");
            const msg = `Namaste Umesh Pattar (Kalikadevi Jewelers) 🙏\nI want to order these ornaments via WhatsApp:\n${lines}\nEst. Total: ${fmtINR(total)}\nName: ${nameVal}\nPhone: ${phoneVal}\nVillage: ${villageVal}\nPayment: ${payVal}`;
            window.open(`https://wa.me/919980084378?text=${encodeURIComponent(msg)}`, "_blank", "noopener");
        });
    }

    // Checkout Submit
    const coForm = document.getElementById("checkout-form");
    if (coForm) {
        coForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const cart = getCart();
            const resBox = document.getElementById("checkout-result");
            if (cart.length === 0) {
                resBox.innerHTML = `<div class="alert-box">${esc(T.cart_empty)}</div>`;
                return;
            }
            await runWithSubmitGuard(coForm, resBox, async () => {
                const payload = {
                    customer_name: document.getElementById("co-name").value,
                    phone: document.getElementById("co-phone").value,
                    village_address: document.getElementById("co-village").value,
                    payment_mode: document.getElementById("co-payment").value,
                    delivery_mode: document.getElementById("co-delivery").value,
                    advance_amount: Number(document.getElementById("co-adv-amt").value || 0),
                    advance_ref: document.getElementById("co-adv-ref").value || "",
                    notes: document.getElementById("co-notes").value || "",
                    items: cart.map((i) => ({ product_id: i.product_id, quantity: i.quantity })),
                };
                const res = await fetch("/api/orders", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                const data = await res.json();
                if (res.status === 401) {
                    window.location.href = "/login?next=/#cart-section";
                    return;
                }
                if (!res.ok) {
                    resBox.innerHTML = `<div class="alert-box">${esc(data.detail || "Order failed")}</div>`;
                    return;
                }
                const o = data.order;
                const wa = data.whatsapp || {};
                const sellerUrl = wa.seller_wa_url || `https://wa.me/919980084378`;
                const autoMsg = wa.auto_enabled
                    ? (LANG === "kn" ? "ನಿಮ್ಮ ಮತ್ತು ಅಂಗಡಿಯ WhatsApp ಸಂಖ್ಯೆಗೆ ಸ್ವಯಂಚಾಲಿತ ದೃಢೀಕರಣ ಕಳುಹಿಸಲಾಗಿದೆ." : "Automatic WhatsApp confirmation sent to both Buyer and Seller (9980084378).")
                    : (LANG === "kn" ? "ಉಮೇಶ್ ಪತ್ತಾರ್ (9980084378) ಅವರಿಗೆ WhatsApp ಮೂಲಕ ದೃಢೀಕರಣ ಕಳುಹಿಸಲು ಕೆಳಗಿನ ಬಟನ್ ಒತ್ತಿರಿ." : "Tap below to send your order receipt directly to Umesh Pattar on WhatsApp (9980084378).");
                localStorage.removeItem("kj_cart");
                renderCart();
                coForm.reset();
                resBox.innerHTML = `
                    <div class="alert-box alert-success">
                        <strong>${LANG === "kn" ? "ಆರ್ಡರ್ ದೃಢೀಕರಿಸಲಾಗಿದೆ!" : "Order Confirmed!"}</strong><br>
                        Order ID: <strong>${esc(o.order_code)}</strong> | Est. Total: <strong>${fmtINR(o.estimated_total)}</strong><br>
                        <p style="margin:0.5em 0;">${esc(autoMsg)}</p>
                        <div style="margin-top:0.6em; display:flex; gap:0.8em; flex-wrap:wrap; align-items:center;">
                            <a class="button-solid" style="margin:0;" href="${esc(sellerUrl)}" target="_blank" rel="noopener">${LANG === "kn" ? "WhatsApp ನಲ್ಲಿ ಕಳುಹಿಸಿ" : "Confirm via WhatsApp (9980084378)"}</a>
                            <a class="button-outline-red" href="/track?q=${encodeURIComponent(o.order_code)}">${esc(T.nav_track)}</a>
                        </div>
                    </div>`;
            });
        });
    }

    // 6. Custom & Repair Request Submit (+ optional reference photo upload)
    async function uploadPhotoFile(fileInput, purpose) {
        if (!fileInput || !fileInput.files || !fileInput.files[0]) return "";
        const fd = new FormData();
        fd.append("file", fileInput.files[0]);
        fd.append("purpose", purpose || "reference");
        const upRes = await fetch("/api/uploads", { method: "POST", body: fd });
        const upData = await upRes.json();
        if (upRes.status === 401) {
            window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname + window.location.hash);
            throw new Error("Login required");
        }
        if (!upRes.ok) {
            throw new Error(upData.detail || "Photo upload failed");
        }
        return upData;
    }

    const repForm = document.getElementById("repair-form");
    if (repForm) {
        repForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const resBox = document.getElementById("repair-result");
            await runWithSubmitGuard(repForm, resBox, async () => {
                const upRes = await uploadPhotoFile(document.getElementById("req-ref-file"), "reference");
                const payload = {
                    request_type: document.getElementById("req-type").value,
                    payment_mode: document.getElementById("req-payment").value,
                    customer_name: document.getElementById("req-name").value,
                    phone: document.getElementById("req-phone").value,
                    village_address: document.getElementById("req-village").value,
                    ornament_type: document.getElementById("req-ornament").value,
                    metal: document.getElementById("req-metal").value,
                    approx_weight: document.getElementById("req-weight").value,
                    description: document.getElementById("req-desc").value,
                    reference_upload_id: upRes ? upRes.public_id : "",
                };
                const res = await fetch("/api/custom-repairs", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                const data = await res.json();
                if (res.status === 401) {
                    window.location.href = "/login?next=/#custom-repair";
                    return;
                }
                if (!res.ok) {
                    resBox.innerHTML = `<div class="alert-box">${esc(data.detail || "Request failed")}</div>`;
                    return;
                }
                const r = data.request;
                const wa = data.whatsapp || {};
                const sellerUrl = wa.seller_wa_url || `https://wa.me/919980084378`;
                const autoMsg = wa.auto_enabled
                    ? (LANG === "kn" ? "ನಿಮ್ಮ ಮತ್ತು ಅಂಗಡಿಯ WhatsApp ಸಂಖ್ಯೆಗೆ ಸ್ವಯಂಚಾಲಿತ ದೃಢೀಕರಣ ಕಳುಹಿಸಲಾಗಿದೆ." : "Automatic WhatsApp confirmation sent to both Buyer and Seller (9980084378).")
                    : (LANG === "kn" ? "ಉಮೇಶ್ ಪತ್ತಾರ್ (9980084378) ಅವರಿಗೆ WhatsApp ಮೂಲಕ ಕಳುಹಿಸಲು ಕೆಳಗಿನ ಬಟನ್ ಒತ್ತಿರಿ." : "Tap below to send your repair/custom details directly to Umesh Pattar on WhatsApp.");
                repForm.reset();
                resBox.innerHTML = `
                    <div class="alert-box alert-success">
                        <strong>${LANG === "kn" ? "ವಿನಂತಿ ಸ್ವೀಕರಿಸಲಾಗಿದೆ!" : "Request Submitted!"}</strong><br>
                        Request ID: <strong>${esc(r.request_code)}</strong><br>
                        <p style="margin:0.5em 0;">${esc(autoMsg)}</p>
                        <div style="margin-top:0.6em; display:flex; gap:0.8em; flex-wrap:wrap; align-items:center;">
                            <a class="button-solid" style="margin:0;" href="${esc(sellerUrl)}" target="_blank" rel="noopener">${LANG === "kn" ? "WhatsApp ನಲ್ಲಿ ಕಳುಹಿಸಿ" : "Send on WhatsApp (9980084378)"}</a>
                            <a class="button-outline-red" href="/track?q=${encodeURIComponent(r.request_code)}">${esc(T.nav_track)}</a>
                        </div>
                    </div>`;
            });
        });
    }

    // 7. Order & Repair Tracker
    const trackForm = document.getElementById("track-form");
    const trackInput = document.getElementById("track-query");
    const trackResults = document.getElementById("track-results");

    async function runTrack(queryVal) {
        if (!trackResults || !queryVal) return;
        const payLabels = { pay_at_shop: T.pay_shop || "Pay at Shop", advance_booking: T.pay_advance || "Booking with Advance" };
        const delLabels = { shop_pickup: T.del_pickup || "Pickup at Shop", local_delivery: T.del_local || "Local Delivery" };
        const reqTypeLabels = { repair: T.req_type_repair || "Jewellery Repair", custom_design: T.req_type_custom || "Custom Ornament Design" };

        const res = await fetch("/api/track?q=" + encodeURIComponent(queryVal));
        const data = await res.json();
        const orders = data.orders || [];
        const repairs = data.repairs || [];
        const statusMap = T.status_labels || {};

        if (orders.length === 0 && repairs.length === 0) {
            trackResults.innerHTML = `<div class="alert-box">${LANG === "kn" ? "ಯಾವುದೇ ಆರ್ಡರ್ ಕಂಡುಬಂದಿಲ್ಲ." : "No matching order or repair request found."}</div>`;
            return;
        }

        let html = "";
        orders.forEach((o) => {
            const itemsList = (o.items || [])
                .map((it) => `<li>${esc(LANG === "kn" ? it.name_kn : it.name_en)} × ${it.quantity} — ${fmtINR(it.line_total)}</li>`)
                .join("");
            const payText = payLabels[o.payment_mode] || o.payment_mode;
            const delText = delLabels[o.delivery_mode] || o.delivery_mode;
            html += `
            <div class="alert-box">
                <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:0.5em;">
                    <strong>Order ${esc(o.order_code)} (${esc(o.customer_name)})</strong>
                    <span class="status-badge">${esc(statusMap[o.status] || o.status)}</span>
                </div>
                <p style="margin:0.4em 0;">${esc(payText)} | ${esc(delText)} | ${esc(T.est_total_label || "Est. Total:")} <strong>${fmtINR(o.estimated_total)}</strong></p>
                <ul style="margin:0.3em 0 0 1.2em; padding:0;">${itemsList}</ul>
            </div>`;
        });

        repairs.forEach((r) => {
            const typeText = reqTypeLabels[r.request_type] || r.request_type;
            html += `
            <div class="alert-box">
                <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:0.5em;">
                    <strong>Request ${esc(r.request_code)} — ${esc(r.ornament_type)}</strong>
                    <span class="status-badge">${esc(statusMap[r.status] || r.status)}</span>
                </div>
                <p style="margin:0.4em 0;">${esc(typeText)} | ${esc(r.metal)}${r.approx_weight ? ` (${esc(r.approx_weight)})` : ""}<br>${esc(r.description)}</p>
            </div>`;
        });
        trackResults.innerHTML = html;
    }

    if (trackForm && trackInput) {
        trackForm.addEventListener("submit", (e) => {
            e.preventDefault();
            runTrack(trackInput.value.trim());
        });
        const urlQ = new URLSearchParams(window.location.search).get("q");
        if (urlQ) {
            trackInput.value = urlQ;
            runTrack(urlQ);
        }
    }

    // Show / Hide Password toggle on auth & reset forms
    document.querySelectorAll(".pw-toggle-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            const target = document.getElementById(btn.dataset.target || "");
            if (!target) return;
            const isHidden = target.type === "password";
            target.type = isHidden ? "text" : "password";
            btn.textContent = isHidden ? (btn.dataset.hide || "Hide") : (btn.dataset.show || "Show");
        });
    });

    // PWA Service Worker registration + bilingual install banner
    if ("serviceWorker" in navigator) {
        window.addEventListener("load", () => {
            navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
        });
    }

    (function initPwaInstall() {
        const banner = document.getElementById("pwa-install-banner");
        const installBtn = document.getElementById("pwa-install-btn");
        const dismissBtn = document.getElementById("pwa-dismiss-btn");
        const closeXBtn = document.getElementById("pwa-close-x");
        const descEl = document.getElementById("pwa-banner-desc");
        const footerBtn = document.getElementById("footer-install-btn");
        const navDownloadBtn = document.getElementById("nav-download-btn");
        const navDownloadLi = navDownloadBtn ? navDownloadBtn.closest(".nav-download-li") : null;
        if (!banner && !footerBtn && !navDownloadBtn) return;

        const isStandalone =
            (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
            window.navigator.standalone === true;
        if (isStandalone) {
            if (navDownloadLi) navDownloadLi.hidden = true;
            return;
        }
        const isAdminPage = window.location.pathname.startsWith("/admin");

        const DISMISS_KEY = "kj_pwa_dismissed_at";
        const DISMISS_TTL_MS = 7 * 24 * 60 * 60 * 1000;
        const isDismissed = () => {
            try {
                const raw = localStorage.getItem(DISMISS_KEY);
                return raw && Date.now() - Number(raw) < DISMISS_TTL_MS;
            } catch (_) {
                return false;
            }
        };
        const markDismissed = () => {
            try {
                localStorage.setItem(DISMISS_KEY, String(Date.now()));
            } catch (_) {}
        };

        const ua = navigator.userAgent || "";
        const isIOS =
            /iPad|iPhone|iPod/.test(ua) ||
            (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
        const isIOSSafari = isIOS && /Safari/i.test(ua) && !/CriOS|FxiOS|EdgiOS/i.test(ua);

        let deferredPrompt = null;

        async function triggerInstall() {
            if (deferredPrompt) {
                const promptEvent = deferredPrompt;
                deferredPrompt = null;
                try {
                    await promptEvent.prompt();
                    const choice = await promptEvent.userChoice;
                    if (banner) banner.hidden = true;
                    if (choice && choice.outcome === "accepted") {
                        if (footerBtn) footerBtn.hidden = true;
                    } else {
                        markDismissed();
                    }
                } catch (_) {
                    if (banner) banner.hidden = true;
                }
                return;
            }
            if (banner) {
                if (descEl) {
                    if (isIOSSafari && window.T && window.T.pwa_ios_tip) {
                        descEl.textContent = window.T.pwa_ios_tip;
                    } else if (window.T && window.T.pwa_manual_tip) {
                        descEl.textContent = window.T.pwa_manual_tip;
                    }
                }
                if (installBtn) installBtn.hidden = true;
                banner.hidden = false;
            }
        }

        window.addEventListener("beforeinstallprompt", (e) => {
            e.preventDefault();
            deferredPrompt = e;
            if (footerBtn) footerBtn.hidden = false;
            if (!isAdminPage && banner && !isDismissed()) {
                setTimeout(() => {
                    if (deferredPrompt && !isDismissed()) {
                        if (installBtn) installBtn.hidden = false;
                        banner.hidden = false;
                    }
                }, 1800);
            }
        });

        if (isIOSSafari) {
            if (footerBtn) footerBtn.hidden = false;
            if (!isAdminPage && banner && !isDismissed()) {
                setTimeout(() => {
                    if (!isDismissed()) {
                        if (descEl && window.T && window.T.pwa_ios_tip) {
                            descEl.textContent = window.T.pwa_ios_tip;
                        }
                        if (installBtn) installBtn.hidden = true;
                        banner.hidden = false;
                    }
                }, 2500);
            }
        }

        const closeBanner = () => {
            if (banner) banner.hidden = true;
            markDismissed();
        };

        if (installBtn) installBtn.addEventListener("click", triggerInstall);
        if (footerBtn) footerBtn.addEventListener("click", triggerInstall);
        if (navDownloadBtn) {
            navDownloadBtn.addEventListener("click", () => {
                if (menuBtn && navMenu) {
                    menuBtn.classList.remove("is-active");
                    navMenu.classList.remove("open");
                }
                triggerInstall();
            });
        }
        if (dismissBtn) dismissBtn.addEventListener("click", closeBanner);
        if (closeXBtn) closeXBtn.addEventListener("click", closeBanner);
        if (banner) {
            banner.addEventListener("click", (e) => {
                if (e.target === banner) closeBanner();
            });
            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape" && !banner.hidden) closeBanner();
            });
        }

        window.addEventListener("appinstalled", () => {
            deferredPrompt = null;
            if (banner) banner.hidden = true;
            if (footerBtn) footerBtn.hidden = true;
            if (navDownloadLi) navDownloadLi.hidden = true;
        });
    })();

    // 9. Sprint 3: Interactive Gold/Silver Calculator, Wishlist, Compare & Admin Photo Uploads
    let compareItems = [];
    const compareBar = document.getElementById("compare-bar");
    const compareBarLabel = document.getElementById("compare-bar-label");
    const openCompareBtn = document.getElementById("open-compare-btn");
    const clearCompareBtn = document.getElementById("clear-compare-btn");
    const compareModal = document.getElementById("compare-modal");
    const closeCompareBtn = document.getElementById("close-compare-btn");
    const compareTableWrap = document.getElementById("compare-table-wrap");

    function updateCompareBar() {
        if (!compareBar) return;
        compareBar.hidden = compareItems.length === 0;
        if (compareBarLabel) {
            compareBarLabel.textContent = compareItems.length < 2
                ? `${T.compare_btn || "Compare"} (1/3) — ${LANG === "kn" ? "ಮತ್ತೊಂದು ಆಯ್ಕೆಮಾಡಿ" : "Pick 1+ more"}`
                : `${T.compare_btn || "Compare"} (${compareItems.length}/3)`;
        }
        if (openCompareBtn) openCompareBtn.disabled = compareItems.length < 2;
        document.querySelectorAll(".compare-btn").forEach((b) => {
            const active = compareItems.some((c) => String(c.id) === String(b.dataset.id));
            b.classList.toggle("active", active);
            const spans = b.querySelectorAll("span");
            if (spans[1]) spans[1].textContent = active ? (T.compare_active || "Comparing") : (T.compare_btn || "Compare");
        });
    }

    function renderCompareModal() {
        if (!compareModal || !compareTableWrap || compareItems.length < 2) return;
        const headers = compareItems.map((it) => `<th><a href="/product/${encodeURIComponent(it.slug)}">${esc(it.name)}</a></th>`).join("");
        const row = (label, fn) => `<tr><th>${esc(label)}</th>${compareItems.map((it) => `<td>${fn(it)}</td>`).join("")}</tr>`;
        compareTableWrap.innerHTML = `
            <table class="admin-table">
                <thead><tr><th>Feature</th>${headers}</tr></thead>
                <tbody>
                    ${row(T.metal_label || "Metal", (it) => esc(it.metal))}
                    ${row(T.weight_label || "Weight", (it) => `${esc(it.weight)} g${it.net ? ` (Net ${esc(it.net)} g)` : ""}`)}
                    ${row(T.making_label || "Making", (it) => fmtINR(it.making))}
                    ${row("Availability", (it) => esc(it.stock))}
                    ${row("HUID", (it) => esc(it.huid || "—"))}
                    ${row(T.est_total_label || "Est. Total", (it) => `<strong>${fmtINR(it.price)}</strong>`)}
                </tbody>
            </table>
            <p class="estimate-note" style="margin-top:0.6em;">${esc(T.estimate_disclaimer || "")}</p>`;
        compareModal.hidden = false;
    }

    if (openCompareBtn) openCompareBtn.addEventListener("click", renderCompareModal);
    if (clearCompareBtn) clearCompareBtn.addEventListener("click", () => { compareItems = []; updateCompareBar(); });
    if (closeCompareBtn && compareModal) closeCompareBtn.addEventListener("click", () => { compareModal.hidden = true; });
    if (compareModal) {
        compareModal.addEventListener("click", (e) => {
            if (e.target === compareModal) compareModal.hidden = true;
        });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && !compareModal.hidden) compareModal.hidden = true;
        });
    }

    function bindCardTools() {
        document.querySelectorAll(".wishlist-btn").forEach((btn) => {
            if (btn.dataset.wishBound === "1") return;
            btn.dataset.wishBound = "1";
            btn.addEventListener("click", async () => {
                const pid = Number(btn.dataset.id);
                const res = await fetch("/api/wishlist/toggle", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ product_id: pid }),
                });
                if (res.status === 401) {
                    window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname + window.location.hash);
                    return;
                }
                if (!res.ok) return;
                const d = await res.json();
                document.querySelectorAll(`.wishlist-btn[data-id="${pid}"]`).forEach((b) => {
                    b.classList.toggle("active", d.saved);
                    b.setAttribute("aria-pressed", d.saved ? "true" : "false");
                    const spans = b.querySelectorAll("span");
                    if (spans.length >= 2) {
                        spans[0].textContent = d.saved ? "♥" : "♡";
                        spans[1].textContent = d.saved ? (T.wish_saved || "Saved") : (T.wish_save || "Save");
                    } else if (window.location.pathname === "/account" && !d.saved) {
                        b.closest("tr")?.remove();
                    }
                });
            });
        });

        document.querySelectorAll(".compare-btn").forEach((btn) => {
            if (btn.dataset.cmpBound === "1") return;
            btn.dataset.cmpBound = "1";
            btn.addEventListener("click", () => {
                const pid = String(btn.dataset.id);
                const idx = compareItems.findIndex((c) => String(c.id) === pid);
                if (idx >= 0) {
                    compareItems.splice(idx, 1);
                } else {
                    if (compareItems.length >= 3) compareItems.shift();
                    compareItems.push({
                        id: pid,
                        slug: btn.dataset.slug || "",
                        name: btn.dataset.name || "",
                        metal: btn.dataset.metal || "",
                        weight: btn.dataset.weight || "",
                        net: btn.dataset.net || "",
                        making: btn.dataset.making || "0",
                        stock: btn.dataset.stock || "",
                        huid: btn.dataset.huid || "",
                        price: btn.dataset.price || "0",
                    });
                }
                updateCompareBar();
            });
        });
    }
    bindCardTools();

    const calcForm = document.getElementById("calc-form");
    if (calcForm) {
        let calcTimer = null;
        async function refreshCalculator() {
            const weightVal = parseFloat(document.getElementById("calc-weight")?.value || "0");
            if (!weightVal || weightVal <= 0) return;
            const payload = {
                metal: document.getElementById("calc-metal")?.value || "22K Gold",
                weight_grams: weightVal,
                wastage_pct: parseFloat(document.getElementById("calc-wastage")?.value || "0") || 0,
                making_mode: document.getElementById("calc-making-mode")?.value || "per_gram",
                making_value: parseFloat(document.getElementById("calc-making-val")?.value || "0") || 0,
                include_gst: !!document.getElementById("calc-gst")?.checked,
            };
            const res = await fetch("/api/calculator/preview", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            if (!res.ok) return;
            const d = await res.json();
            const est = d.estimate || {};
            const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = fmtINR(v || 0); };
            setTxt("calc-out-metal", est.estimated_metal_value);
            setTxt("calc-out-wastage", est.estimated_wastage);
            setTxt("calc-out-making", est.estimated_making);
            setTxt("calc-out-gst", est.estimated_gst);
            setTxt("calc-out-total", est.estimated_total);
        }
        calcForm.querySelectorAll("input, select").forEach((inp) => {
            if (inp.type === "file") return;
            inp.addEventListener("input", () => {
                clearTimeout(calcTimer);
                calcTimer = setTimeout(refreshCalculator, 180);
            });
            inp.addEventListener("change", refreshCalculator);
        });
        refreshCalculator();

        calcForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const outBox = document.getElementById("calc-quote-result");
            await runWithSubmitGuard(calcForm, outBox, async () => {
                const upRes = await uploadPhotoFile(document.getElementById("quote-ref-file"), "reference");
                const payload = {
                    metal: document.getElementById("calc-metal").value,
                    weight_grams: parseFloat(document.getElementById("calc-weight").value),
                    wastage_pct: parseFloat(document.getElementById("calc-wastage").value || "0") || 0,
                    making_mode: document.getElementById("calc-making-mode").value,
                    making_value: parseFloat(document.getElementById("calc-making-val").value || "0") || 0,
                    include_gst: !!document.getElementById("calc-gst").checked,
                    notes: document.getElementById("quote-notes")?.value || "",
                    reference_upload_id: upRes ? upRes.public_id : "",
                };
                const res = await fetch("/api/quotations", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                const d = await res.json();
                if (res.status === 401) {
                    window.location.href = "/login?next=/#gold-calculator";
                    return;
                }
                if (!res.ok) {
                    outBox.innerHTML = `<div class="alert-box">${esc(d.detail || "Quote request failed")}</div>`;
                    return;
                }
                const q = d.quotation;
                const refFile = document.getElementById("quote-ref-file");
                if (refFile) refFile.value = "";
                const noteEl = document.getElementById("quote-notes");
                if (noteEl) noteEl.value = "";
                outBox.innerHTML = `
                    <div class="alert-box alert-success">
                        <strong>${LANG === "kn" ? "ದರಪಟ್ಟಿ ವಿನಂತಿ ಕಳುಹಿಸಲಾಗಿದೆ!" : "Shop Quote Requested!"}</strong><br>
                        Quote ID: <strong>${esc(q.quote_code)}</strong> • ${esc(T.est_total_label)} ${fmtINR(q.estimated_total)}
                        <div style="margin-top:0.6em; display:flex; gap:0.7em; flex-wrap:wrap;">
                            <a class="button-solid" style="margin:0;" href="${esc(d.seller_wa_url || "https://wa.me/919980084378")}" target="_blank" rel="noopener">WhatsApp Seller</a>
                            <a class="button-outline-red" href="/account#my-quotations">My Account Quotations</a>
                        </div>
                    </div>`;
            });
        });
    }

    document.querySelectorAll(".admin-photo-upload-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
            const form = btn.closest("form");
            const fileEl = form ? form.querySelector(".admin-photo-file") : null;
            const urlEl = form ? form.querySelector(".prod-img-url") : null;
            if (!fileEl || !fileEl.files || !fileEl.files[0]) return;
            const origText = btn.textContent;
            btn.disabled = true;
            btn.textContent = "Uploading...";
            try {
                const upRes = await uploadPhotoFile(fileEl, "product");
                if (urlEl && upRes && upRes.url) {
                    urlEl.value = upRes.url;
                    btn.textContent = "Uploaded!";
                    setTimeout(() => { btn.textContent = origText; }, 1600);
                }
            } catch (err) {
                btn.textContent = origText;
                alert(err.message || "Photo upload failed");
            } finally {
                btn.disabled = false;
            }
        });
    });

    // 10. Native App Shell Bottom Tab Switching & More Menu
    (function setupAppShell() {
        const activePage = document.body.dataset.activePage || "home";
        const tabLinks = document.querySelectorAll(".app-bottom-nav .app-tab-item[data-app-tab]");

        function switchHomeTab(tabName) {
            const valid = /^(shop|calc|repair|cart)$/.test(tabName) ? tabName : "shop";
            document.body.dataset.appTab = valid;
            tabLinks.forEach((el) => {
                if (activePage === "home") {
                    el.classList.toggle("active", el.dataset.appTab === valid);
                }
            });
            window.scrollTo({ top: 0, behavior: "auto" });
        }

        if (activePage === "home") {
            switchHomeTab(document.body.dataset.appTab || "shop");
        }

        tabLinks.forEach((link) => {
            const tab = link.dataset.appTab;
            if (!tab || tab === "account") return;
            link.addEventListener("click", (e) => {
                if (activePage === "home" && document.body.classList.contains("is-pwa-app")) {
                    e.preventDefault();
                    switchHomeTab(tab);
                    try {
                        const url = new URL(window.location.href);
                        url.searchParams.set("app_tab", tab);
                        window.history.replaceState({}, "", url.toString());
                    } catch (_) {}
                }
            });
        });

        document.querySelectorAll("[data-jump-tab]").forEach((btn) => {
            btn.addEventListener("click", () => {
                if (activePage === "home") switchHomeTab(btn.dataset.jumpTab);
            });
        });

        const moreBtn = document.getElementById("app-more-btn");
        const moreSheet = document.getElementById("app-more-sheet");
        const moreClose = document.getElementById("app-more-close");
        if (moreBtn && moreSheet) {
            moreBtn.addEventListener("click", () => { moreSheet.hidden = false; });
        }
        if (moreClose && moreSheet) {
            moreClose.addEventListener("click", () => { moreSheet.hidden = true; });
        }
        if (moreSheet) {
            moreSheet.addEventListener("click", (e) => {
                if (e.target === moreSheet) moreSheet.hidden = true;
            });
            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape" && !moreSheet.hidden) moreSheet.hidden = true;
            });
        }
    })();
})();
