(() => {
	const SVG_NS = "http://www.w3.org/2000/svg";
	const ALIASES = { jpg: "jpeg", tif: "tiff", heif: "heic" };
	const RENDERABLE = new Set([
		"png",
		"jpeg",
		"webp",
		"avif",
		"gif",
		"bmp",
		"ico",
	]);
	const QUALITY_FMTS = new Set(["jpeg", "webp", "avif"]);
	const DEFAULT_TARGETS = ["pdf", "webp", "jpeg", "png", "avif"];
	const DEFAULT_ARCHIVES = [
		"zip",
		"7z",
		"tar.zst",
		"tar.xz",
		"tar.lz4",
		"tar.gz",
		"tar.bz2",
		"tar",
	];
	const PDF_DROP_HINTS = {
		merge: "drop_pdf_hint",
		images: "drop_images_hint",
		split: "drop_split_hint",
		compress: "drop_compress_hint",
	};
	const PDF_SUBMIT_LABELS = {
		merge: "btn_merge",
		images: "btn_images_pdf",
		split: "btn_split",
		compress: "btn_compress",
	};
	const VALID_THEMES = new Set(["light", "dark", "amoled"]);
	const THEME_OPTIONS = [
		["auto", "ic-auto-theme", "theme_auto"],
		["light", "ic-sun", "theme_light"],
		["dark", "ic-moon", "theme_dark"],
		["amoled", "ic-contrast", "theme_amoled"],
	];

	const state = {
		locale: "en",
		localeMode: localStorage.getItem("fc_locale") || "auto",
		themeMode: localStorage.getItem("fc_theme") || "auto",
		ui: {},
		formats: {
			image_inputs: [],
			conversions: {},
			archive_formats: DEFAULT_ARCHIVES,
		},
		convFiles: [],
		convTarget: "pdf",
		convArchive: "tar.zst",
		pdfMode: "merge",
		pdfFiles: [],
		pdfArchive: "tar.zst",
		pdfPreset: "ebook",
		lastUrl: null,
	};

	const $ = (id) => document.getElementById(id);
	const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
	const dynRules = new Map();
	let dynFlushPending = false;
	const dynSheet =
		typeof CSSStyleSheet !== "undefined" &&
		"replaceSync" in CSSStyleSheet.prototype
			? new CSSStyleSheet()
			: null;
	if (dynSheet) {
		document.adoptedStyleSheets = [...document.adoptedStyleSheets, dynSheet];
	}

	function flushDynSheet() {
		dynFlushPending = false;
		if (!dynSheet) return;
		const css = Array.from(
			dynRules.entries(),
			([sel, body]) => `${sel}{${body}}`,
		).join("");
		dynSheet.replaceSync(css);
	}

	function setDynRule(selector, body) {
		if (!dynSheet) return;
		if (body === null) {
			if (!dynRules.delete(selector)) return;
		} else {
			dynRules.set(selector, body);
		}
		if (!dynFlushPending) {
			dynFlushPending = true;
			requestAnimationFrame(flushDynSheet);
		}
	}

	function rubberband(overshoot, dimension, constant = 0.34) {
		return (
			(overshoot * dimension * constant) /
			(dimension + constant * Math.abs(overshoot))
		);
	}

	function initLiquidRefractionMap() {
		const feImage = $("lg-disp-map");
		if (!feImage) return;
		// 2x supersampled Snell-profile capsule bezel map (neutral 128,128 interior, alpha 255).
		const w = 256;
		const h = 128;
		const canvas = document.createElement("canvas");
		canvas.width = w;
		canvas.height = h;
		const ctx = canvas.getContext("2d");
		if (!ctx) return;
		const img = ctx.createImageData(w, h);
		const data = img.data;
		for (let y = 0; y < h; y++) {
			const ny = (y / (h - 1)) * 2 - 1;
			for (let x = 0; x < w; x++) {
				const nx = (x / (w - 1)) * 2 - 1;
				const edgeX = Math.max(0, (Math.abs(nx) - 0.8) / 0.2);
				const edgeY = Math.max(0, (Math.abs(ny) - 0.6) / 0.4);
				const dist = Math.min(1, Math.hypot(edgeX, edgeY));
				const bend = dist > 0 ? Math.sin(dist * (Math.PI / 2)) * dist : 0;
				const dx = Math.sign(nx) * bend * 0.78;
				const dy = Math.sign(ny) * bend * 0.82;
				const idx = (y * w + x) * 4;
				data[idx] = Math.round(128 + dx * 127);
				data[idx + 1] = Math.round(128 + dy * 127);
				data[idx + 2] = 128;
				data[idx + 3] = 255;
			}
		}
		ctx.putImageData(img, 0, 0);
		feImage.setAttribute("href", canvas.toDataURL("image/png"));
	}

	function bindLiquidButtons() {
		const selector =
			".primary-pill, .glass-chip, .glass-icon-btn, .glass-icon-link, .dl-pill, .drop-badge";
		let seq = 0;
		const getKey = (el) => {
			if (!el.dataset.liq) {
				seq += 1;
				el.dataset.liq = `b${seq}`;
			}
			return `[data-liq="${el.dataset.liq}"]`;
		};
		const resetBtn = (el) => {
			delete el.dataset.pulling;
			delete el.dataset.pressed;
			if (el.dataset.liq) setDynRule(`[data-liq="${el.dataset.liq}"]`, null);
		};
		const updatePull = (el, event, pressed) => {
			if (reduceMotion.matches || el.disabled) return;
			const rect = el.getBoundingClientRect();
			const dx = event.clientX - (rect.left + rect.width / 2);
			const dy = event.clientY - (rect.top + rect.height / 2);
			const pullScale = pressed ? 0.4 : 0.2;
			const mx = rubberband(dx * pullScale, pressed ? 22 : 14);
			const my = rubberband(dy * pullScale, pressed ? 16 : 10);
			el.dataset.pulling = "true";
			setDynRule(
				getKey(el),
				`--mx:${mx.toFixed(1)}px;--my:${my.toFixed(1)}px;`,
			);
		};

		let activeBtn = null;
		document.addEventListener("pointerdown", (event) => {
			const el = event.target.closest(selector);
			if (!el || el.disabled) return;
			activeBtn = el;
			el.dataset.pressed = "true";
			updatePull(el, event, true);
		});
		document.addEventListener("pointermove", (event) => {
			if (activeBtn) {
				updatePull(activeBtn, event, true);
				return;
			}
			const el = event.target.closest(selector);
			if (el && !el.disabled) updatePull(el, event, false);
		});
		document.addEventListener(
			"pointerleave",
			(event) => {
				const el =
					event.target instanceof Element
						? event.target.closest(selector)
						: null;
				if (el && el !== activeBtn) resetBtn(el);
			},
			true,
		);
		for (const endEvt of ["pointerup", "pointercancel"]) {
			document.addEventListener(endEvt, () => {
				if (!activeBtn) return;
				resetBtn(activeBtn);
				activeBtn = null;
			});
		}
	}

	function t(key, vars = {}) {
		const raw = state.ui[key] || key;
		return raw.replace(/\{(\w+)\}/g, (_, name) =>
			name in vars ? String(vars[name]) : `{${name}}`,
		);
	}

	function formatBytes(bytes) {
		if (bytes < 1024) return `${bytes} B`;
		if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
		return `${(bytes / 1048576).toFixed(2)} MB`;
	}

	function guessExt(filename) {
		const dot = filename.lastIndexOf(".");
		if (dot === -1) return "";
		const ext = filename.slice(dot + 1).toLowerCase();
		return ALIASES[ext] || ext;
	}

	function revokePreview(item) {
		if (item.url) {
			URL.revokeObjectURL(item.url);
			item.url = null;
		}
	}

	function wrapFile(file) {
		const ext = guessExt(file.name);
		return {
			file,
			ext,
			url: RENDERABLE.has(ext) ? URL.createObjectURL(file) : null,
		};
	}

	function createElement(tag, className, text) {
		const node = document.createElement(tag);
		if (className) node.className = className;
		if (text !== undefined) node.textContent = text;
		return node;
	}

	function createSvgIcon(symbolId, className = "icon") {
		const svg = document.createElementNS(SVG_NS, "svg");
		svg.setAttribute("class", className);
		svg.setAttribute("aria-hidden", "true");
		const use = document.createElementNS(SVG_NS, "use");
		use.setAttribute("href", `#${symbolId}`);
		svg.append(use);
		return svg;
	}

	function syncSegmentedButtons(container, buttons, activeIndex) {
		const hasActive = activeIndex >= 0 && activeIndex < buttons.length;
		container.dataset.empty = hasActive ? "false" : "true";
		if (hasActive) container.dataset.active = String(activeIndex);
		buttons.forEach((btn, idx) => {
			const selected = idx === activeIndex;
			btn.classList.toggle("active", selected);
			if (btn.getAttribute("role") === "tab") {
				btn.setAttribute("aria-selected", String(selected));
			} else {
				btn.setAttribute("aria-pressed", String(selected));
			}
		});
	}

	function bindGlassSegmented(container, attr, onSelect) {
		const buttons = Array.from(container.querySelectorAll(`[data-${attr}]`));
		const ruleSel = `#${container.id}`;
		const selectByIndex = (idx) => {
			if (idx < 0 || idx >= buttons.length) return;
			const target = buttons[idx];
			if (target.disabled) return;
			if (
				container.dataset.active === String(idx) &&
				target.classList.contains("active")
			) {
				return;
			}
			syncSegmentedButtons(container, buttons, idx);
			onSelect(target.dataset[attr]);
		};

		let drag = null;
		const finishDrag = (releaseX) => {
			if (!drag) return;
			const { segWidth, vx } = drag;
			if (!reduceMotion.matches && typeof releaseX === "number") {
				const momentum = Math.max(
					-segWidth * 0.6,
					Math.min(segWidth * 0.6, vx * 36),
				);
				const targetIdx = Math.round((releaseX + momentum) / segWidth);
				const clamped = Math.max(0, Math.min(buttons.length - 1, targetIdx));
				selectByIndex(clamped);
			}
			drag = null;
			delete container.dataset.dragging;
			setDynRule(ruleSel, null);
		};

		container.addEventListener("pointerdown", (event) => {
			if (event.button !== 0) return;
			const rect = container.getBoundingClientRect();
			const innerWidth = Math.max(1, rect.width - 8);
			const segWidth = innerWidth / buttons.length;
			const rawClickIdx = Math.floor(
				Math.min(
					0.9999,
					Math.max(0, (event.clientX - rect.left - 4) / innerWidth),
				) * buttons.length,
			);
			const activeIdx = Number(container.dataset.active || "0");
			const startX = activeIdx * segWidth;
			const grabOffset =
				rawClickIdx === activeIdx
					? event.clientX - (rect.left + 4 + startX)
					: segWidth / 2;
			container.setPointerCapture(event.pointerId);
			container.dataset.dragging = "true";
			drag = {
				rect,
				segWidth,
				maxX: Math.max(0, innerWidth - segWidth),
				grabOffset,
				lastX: startX,
				lastT: performance.now(),
				vx: 0,
			};
			selectByIndex(rawClickIdx);
			const initialX = Math.max(0, Math.min(drag.maxX, rawClickIdx * segWidth));
			drag.lastX = initialX;
			setDynRule(
				ruleSel,
				`--drag-x:${initialX.toFixed(1)}px;--drag-sx:1.05;--drag-sy:1.07;`,
			);
		});
		container.addEventListener("pointermove", (event) => {
			if (!drag) return;
			const now = performance.now();
			const rawX = event.clientX - drag.rect.left - 4 - drag.grabOffset;
			let x = rawX;
			if (rawX < 0) x = -rubberband(-rawX, drag.segWidth);
			else if (rawX > drag.maxX) {
				x = drag.maxX + rubberband(rawX - drag.maxX, drag.segWidth);
			}
			const dt = Math.max(8, now - drag.lastT);
			const instVx = (x - drag.lastX) / dt;
			drag.vx = drag.vx * 0.55 + instVx * 0.45;
			drag.lastX = x;
			drag.lastT = now;

			if (!reduceMotion.matches) {
				const speed = Math.min(1, Math.abs(drag.vx) * 0.9);
				const sx = 1.05 + speed * 0.14;
				const sy = 1.07 - speed * 0.11;
				setDynRule(
					ruleSel,
					`--drag-x:${x.toFixed(1)}px;--drag-sx:${sx.toFixed(3)};--drag-sy:${sy.toFixed(3)};`,
				);
			}
			const hoveredIdx = Math.max(
				0,
				Math.min(buttons.length - 1, Math.round(x / drag.segWidth)),
			);
			selectByIndex(hoveredIdx);
		});
		for (const endEvt of ["pointerup", "pointercancel"]) {
			container.addEventListener(endEvt, () => {
				finishDrag(drag ? drag.lastX : undefined);
			});
		}
		container.addEventListener("click", (event) => {
			const target = event.target.closest(`[data-${attr}]`);
			if (!target) return;
			selectByIndex(buttons.indexOf(target));
		});
		container.addEventListener("keydown", (event) => {
			if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
			const step = event.key === "ArrowRight" ? 1 : -1;
			let idx = Number(container.dataset.active || "0");
			for (let i = 0; i < buttons.length; i++) {
				idx = (idx + step + buttons.length) % buttons.length;
				if (!buttons[idx].disabled) {
					event.preventDefault();
					selectByIndex(idx);
					buttons[idx].focus();
					break;
				}
			}
		});
	}

	function bindChipGroup(container, attr, onSelect) {
		container.addEventListener("click", (event) => {
			const target = event.target.closest(`[data-${attr}]`);
			if (!target || target.disabled) return;
			for (const node of container.querySelectorAll(`[data-${attr}]`)) {
				const selected = node === target;
				node.classList.toggle("active", selected);
				node.setAttribute("aria-pressed", String(selected));
			}
			onSelect(target.dataset[attr]);
		});
	}

	function renderArchiveChips(container, formats, activeFormat) {
		container.textContent = "";
		for (const fmt of formats) {
			const selected = fmt === activeFormat;
			const chip = createElement(
				"button",
				`glass-chip${selected ? " active" : ""}`,
				fmt,
			);
			chip.type = "button";
			chip.dataset.archive = fmt;
			chip.setAttribute("aria-pressed", String(selected));
			container.append(chip);
		}
	}

	function bindDropzone(zone, input, onFiles) {
		zone.addEventListener("click", () => input.click());
		zone.addEventListener("keydown", (event) => {
			if (event.key === "Enter" || event.key === " ") {
				event.preventDefault();
				input.click();
			}
		});
		input.addEventListener("change", () => {
			if (input.files?.length) onFiles(Array.from(input.files));
			input.value = "";
		});
		for (const name of ["dragenter", "dragover"]) {
			zone.addEventListener(name, (event) => {
				event.preventDefault();
				zone.classList.add("drag-over");
			});
		}
		for (const name of ["dragleave", "drop"]) {
			zone.addEventListener(name, (event) => {
				event.preventDefault();
				zone.classList.remove("drag-over");
			});
		}
		zone.addEventListener("drop", (event) => {
			if (event.dataTransfer?.files?.length) {
				onFiles(Array.from(event.dataTransfer.files));
			}
		});
	}

	function renderList(listEl, items, reorderable, onMove, onRemove) {
		listEl.textContent = "";
		items.forEach((item, index) => {
			const row = createElement("li", "file-row");
			if (item.url) {
				const img = createElement("img", "thumb");
				img.src = item.url;
				img.alt = "";
				row.append(img);
			} else {
				row.append(
					createElement("span", "ext-badge", (item.ext || "file").slice(0, 4)),
				);
			}

			const meta = createElement("div", "file-meta");
			meta.append(
				createElement("span", "file-name", item.file.name),
				createElement("span", "file-size", formatBytes(item.file.size)),
			);

			const actions = createElement("div", "row-actions");
			if (reorderable) {
				const moves = [
					["ic-up", -1, "move_up", index === 0],
					["ic-down", 1, "move_down", index === items.length - 1],
				];
				for (const [symbol, delta, key, disabled] of moves) {
					const btn = createElement("button", "glass-icon-btn");
					btn.type = "button";
					btn.title = t(key);
					btn.ariaLabel = t(key);
					btn.disabled = disabled;
					btn.append(createSvgIcon(symbol, "icon icon-sm"));
					btn.addEventListener("click", () => onMove(index, delta));
					actions.append(btn);
				}
			}

			const removeBtn = createElement("button", "glass-icon-btn");
			removeBtn.type = "button";
			removeBtn.title = t("remove_file");
			removeBtn.ariaLabel = t("remove_file");
			removeBtn.append(createSvgIcon("ic-close", "icon icon-sm"));
			removeBtn.addEventListener("click", () => onRemove(index));
			actions.append(removeBtn);

			row.append(meta, actions);
			listEl.append(row);
		});
	}

	function commonTargets(items) {
		const map = state.formats.conversions || {};
		if (!items.length || !Object.keys(map).length) {
			return new Set(DEFAULT_TARGETS);
		}
		let common = null;
		for (const item of items) {
			if (!map[item.ext]) continue;
			const allowed = new Set(map[item.ext]);
			common =
				common === null
					? allowed
					: new Set([...common].filter((fmt) => allowed.has(fmt)));
		}
		return common ?? new Set(DEFAULT_TARGETS);
	}

	function updateConvert() {
		const count = state.convFiles.length;
		$("conv-list-wrap").hidden = count === 0;
		$("conv-count").textContent = String(count);
		renderList($("conv-list"), state.convFiles, false, null, (index) => {
			revokePreview(state.convFiles[index]);
			state.convFiles.splice(index, 1);
			updateConvert();
		});

		const allowed = commonTargets(state.convFiles);
		const formatBar = $("conv-formats");
		const buttons = Array.from(formatBar.querySelectorAll("[data-format]"));
		if (count > 0 && allowed.size > 0 && !allowed.has(state.convTarget)) {
			const fallback = buttons
				.map((btn) => btn.dataset.format)
				.find((fmt) => allowed.has(fmt));
			if (fallback) state.convTarget = fallback;
		}
		let activeIdx = -1;
		buttons.forEach((btn, idx) => {
			const enabled = count === 0 || allowed.has(btn.dataset.format);
			btn.disabled = !enabled;
			if (enabled && btn.dataset.format === state.convTarget) activeIdx = idx;
		});
		syncSegmentedButtons(formatBar, buttons, activeIdx);

		const noMatch = count > 0 && allowed.size === 0;
		$("conv-no-match").hidden = !noMatch;
		const imgSet = new Set(state.formats.image_inputs || []);
		const showImageOpts =
			count > 0 &&
			(state.convFiles.some((item) => imgSet.has(item.ext)) ||
				QUALITY_FMTS.has(state.convTarget));
		$("opt-quality").hidden = !(
			showImageOpts && QUALITY_FMTS.has(state.convTarget)
		);
		$("opt-max-dim").hidden = !showImageOpts;
		$("opt-archive").hidden = count < 2;
		$("opt-direct").hidden = count > 1;
		$("conv-advanced").hidden =
			$("opt-quality").hidden &&
			$("opt-max-dim").hidden &&
			$("opt-direct").hidden;
		$("conv-submit").disabled = count === 0 || noMatch;
		$("conv-submit").textContent =
			count >= 2 ? t("btn_convert_batch", { count }) : t("btn_convert");
	}

	function updatePdf() {
		const mode = state.pdfMode;
		const single = mode === "split" || mode === "compress";
		$("pdf-input").multiple = !single;
		$("pdf-input").accept =
			mode === "images" ? "image/*" : ".pdf,application/pdf";
		$("pdf-drop-hint").textContent = t(PDF_DROP_HINTS[mode]);
		$("pdf-opt-name-wrap").hidden = single;
		$("pdf-opt-max-dim").hidden = mode !== "images";
		$("pdf-opt-split").hidden = mode !== "split";
		$("pdf-opt-compress").hidden = mode !== "compress";
		$("pdf-preset-desc").textContent = t(`preset_${state.pdfPreset}_desc`);
		if (mode === "merge" && $("pdf-output-name").value === "images.pdf") {
			$("pdf-output-name").value = "merged.pdf";
		}
		if (mode === "images" && $("pdf-output-name").value === "merged.pdf") {
			$("pdf-output-name").value = "images.pdf";
		}

		const count = state.pdfFiles.length;
		$("pdf-list-wrap").hidden = count === 0;
		$("pdf-count").textContent = String(count);
		renderList(
			$("pdf-list"),
			state.pdfFiles,
			!single,
			(index, delta) => {
				const target = index + delta;
				if (target < 0 || target >= state.pdfFiles.length) return;
				const [moved] = state.pdfFiles.splice(index, 1);
				state.pdfFiles.splice(target, 0, moved);
				updatePdf();
			},
			(index) => {
				revokePreview(state.pdfFiles[index]);
				state.pdfFiles.splice(index, 1);
				updatePdf();
			},
		);
		$("pdf-submit").textContent = t(PDF_SUBMIT_LABELS[mode]);
		$("pdf-submit").disabled = mode === "merge" ? count < 2 : count < 1;
	}

	function showResult(
		box,
		{ filename, sizeBytes, originalBytes, url, isBlob, ms },
	) {
		box.hidden = false;
		box.className = "result ok";
		box.textContent = "";

		const top = createElement("div", "result-top");
		const info = createElement("div", "result-info");
		const metrics = createElement("div", "result-metrics");
		const sizeText = originalBytes
			? `${formatBytes(originalBytes)} → ${formatBytes(sizeBytes)}`
			: formatBytes(sizeBytes);
		metrics.append(createElement("span", "", sizeText));

		if (originalBytes) {
			const pct = Math.round((1 - sizeBytes / originalBytes) * 100);
			if (pct !== 0) {
				const badgeClass = pct > 0 ? "delta-badge" : "delta-badge neutral";
				const badgeText =
					pct > 0
						? t("result_saved", { percent: pct })
						: t("result_larger", { percent: Math.abs(pct) });
				metrics.append(createElement("span", badgeClass, badgeText));
			}
		}
		if (ms) metrics.append(createElement("span", "", t("result_time", { ms })));

		info.append(createElement("span", "result-name", filename), metrics);
		const link = createElement("a", "dl-pill");
		link.href = url;
		if (isBlob) link.download = filename;
		link.append(
			createSvgIcon("ic-download", "icon icon-sm"),
			createElement("span", "", t("btn_download")),
		);
		top.append(info, link);
		box.append(top);
	}

	function showError(box, message) {
		box.hidden = false;
		box.className = "result err";
		box.textContent = message;
	}

	async function submitRequest(endpoint, data, btn, box, refresh) {
		box.hidden = true;
		btn.disabled = true;
		btn.textContent = t("btn_converting");
		try {
			const response = await fetch(
				`${endpoint}?lang=${encodeURIComponent(state.locale)}`,
				{ method: "POST", body: data },
			);
			const ms = response.headers.get("x-process-time-ms");
			if (!response.ok) {
				const err = await response.json();
				showError(
					box,
					t("status_error", {
						status: response.status,
						detail: err.detail || JSON.stringify(err),
					}),
				);
				return;
			}
			const contentType = response.headers.get("content-type") || "";
			if (!contentType.includes("application/json")) {
				if (state.lastUrl) URL.revokeObjectURL(state.lastUrl);
				const blob = await response.blob();
				const url = URL.createObjectURL(blob);
				state.lastUrl = url;
				const match = (response.headers.get("content-disposition") || "").match(
					/filename="([^"]+)"/,
				);
				const origBytes =
					Number(response.headers.get("x-original-size-bytes") || "0") ||
					undefined;
				showResult(box, {
					filename: match ? match[1] : "converted",
					sizeBytes: blob.size,
					originalBytes: origBytes,
					url,
					isBlob: true,
					ms,
				});
				return;
			}
			const payload = await response.json();
			showResult(box, {
				filename: payload.filename,
				sizeBytes: payload.size_bytes,
				originalBytes: payload.extra?.original_size_bytes,
				url: payload.download_url,
				isBlob: false,
				ms,
			});
		} catch (err) {
			showError(box, t("network_error", { detail: String(err) }));
		} finally {
			refresh();
		}
	}

	function setMenuOpen(menuId, btnId, open) {
		$(menuId).hidden = !open;
		$(btnId).setAttribute("aria-expanded", String(open));
	}

	function closeMenus() {
		setMenuOpen("lang-menu", "lang-btn", false);
		setMenuOpen("theme-menu", "theme-toggle", false);
	}

	function applyTheme(mode) {
		state.themeMode = VALID_THEMES.has(mode) ? mode : "auto";
		if (state.themeMode === "auto") {
			delete document.documentElement.dataset.theme;
			localStorage.removeItem("fc_theme");
		} else {
			document.documentElement.dataset.theme = state.themeMode;
			localStorage.setItem("fc_theme", state.themeMode);
		}
		renderThemeMenu();
	}

	function renderThemeMenu() {
		const menu = $("theme-menu");
		menu.textContent = "";
		for (const [mode, iconId, labelKey] of THEME_OPTIONS) {
			const active = state.themeMode === mode;
			const item = createElement(
				"button",
				`menu-item${active ? " active" : ""}`,
			);
			item.type = "button";
			item.setAttribute("role", "menuitemradio");
			item.setAttribute("aria-checked", String(active));
			const label = createElement("span", "menu-item-label");
			label.append(
				createSvgIcon(iconId, "icon icon-sm"),
				createElement("span", "", t(labelKey)),
			);
			item.append(label, createSvgIcon("ic-check", "menu-check"));
			item.addEventListener("click", () => {
				applyTheme(mode);
				closeMenus();
			});
			menu.append(item);
		}
	}

	function makeLangItem(label, code, active, onClick) {
		const item = createElement("button", `menu-item${active ? " active" : ""}`);
		item.type = "button";
		item.setAttribute("role", "menuitemradio");
		item.setAttribute("aria-checked", String(active));
		const meta = createElement("span", "menu-item-meta");
		meta.append(
			createElement("span", "menu-code", code),
			createSvgIcon("ic-check", "menu-check"),
		);
		item.append(createElement("span", "", label), meta);
		item.addEventListener("click", onClick);
		return item;
	}

	function renderLangMenu(available, labels) {
		const menu = $("lang-menu");
		menu.textContent = "";
		menu.append(
			makeLangItem(
				t("lang_auto"),
				state.locale,
				state.localeMode === "auto",
				() => {
					state.localeMode = "auto";
					localStorage.removeItem("fc_locale");
					closeMenus();
					loadLocale("");
				},
			),
		);
		menu.append(createElement("div", "menu-divider"));
		for (const code of available) {
			menu.append(
				makeLangItem(
					labels[code] || code.toUpperCase(),
					code,
					state.localeMode === code,
					() => {
						state.localeMode = code;
						localStorage.setItem("fc_locale", code);
						closeMenus();
						loadLocale(code);
					},
				),
			);
		}
	}

	async function loadLocale(requested) {
		const query = requested ? `?lang=${encodeURIComponent(requested)}` : "";
		const response = await fetch(`/api/v1/i18n${query}`);
		if (!response.ok) return;
		const data = await response.json();
		state.locale = data.locale;
		state.ui = data.ui || {};
		document.documentElement.lang = state.locale;
		for (const node of document.querySelectorAll("[data-i18n]")) {
			if (node.dataset.i18n in state.ui) {
				node.textContent = state.ui[node.dataset.i18n];
			}
		}
		for (const node of document.querySelectorAll("[data-i18n-placeholder]")) {
			if (node.dataset.i18nPlaceholder in state.ui) {
				node.placeholder = state.ui[node.dataset.i18nPlaceholder];
			}
		}
		const langLabel = t("label_language");
		$("lang-btn").title = langLabel;
		$("lang-btn").ariaLabel = langLabel;
		const themeLabel = t("theme_toggle");
		$("theme-toggle").title = themeLabel;
		$("theme-toggle").ariaLabel = themeLabel;
		renderThemeMenu();
		renderLangMenu(data.available_locales || [], data.locale_labels || {});
		updateConvert();
		updatePdf();
	}

	applyTheme(state.themeMode);
	$("theme-toggle").addEventListener("click", (event) => {
		event.stopPropagation();
		const open = $("theme-menu").hidden;
		closeMenus();
		setMenuOpen("theme-menu", "theme-toggle", open);
	});
	$("lang-btn").addEventListener("click", (event) => {
		event.stopPropagation();
		const open = $("lang-menu").hidden;
		closeMenus();
		setMenuOpen("lang-menu", "lang-btn", open);
	});
	document.addEventListener("click", (event) => {
		if (!event.target.closest(".menu-wrap")) closeMenus();
	});
	document.addEventListener("keydown", (event) => {
		if (event.key === "Escape") closeMenus();
	});

	bindGlassSegmented($("main-tabs"), "tab", (tab) => {
		$("panel-convert").hidden = tab !== "convert";
		$("panel-pdf").hidden = tab !== "pdf";
	});
	bindGlassSegmented($("conv-formats"), "format", (fmt) => {
		state.convTarget = fmt;
		updateConvert();
	});
	bindGlassSegmented($("pdf-modes"), "mode", (mode) => {
		state.pdfMode = mode;
		state.pdfFiles.forEach(revokePreview);
		state.pdfFiles = [];
		$("pdf-result").hidden = true;
		updatePdf();
	});
	bindGlassSegmented($("pdf-presets"), "preset", (preset) => {
		state.pdfPreset = preset;
		$("pdf-preset-desc").textContent = t(`preset_${preset}_desc`);
	});

	bindDropzone($("conv-dropzone"), $("conv-input"), (files) => {
		for (const file of files) state.convFiles.push(wrapFile(file));
		updateConvert();
	});
	$("conv-clear").addEventListener("click", () => {
		state.convFiles.forEach(revokePreview);
		state.convFiles = [];
		$("conv-result").hidden = true;
		updateConvert();
	});
	bindChipGroup($("conv-archive-pills"), "archive", (fmt) => {
		state.convArchive = fmt;
	});
	$("conv-quality").addEventListener("input", () => {
		$("conv-quality-out").textContent = $("conv-quality").value;
	});
	$("conv-submit").addEventListener("click", () => {
		const isBatch = state.convFiles.length >= 2;
		const data = new FormData();
		if (isBatch) {
			for (const item of state.convFiles) data.append("files", item.file);
			data.append("archive_format", state.convArchive);
		} else {
			data.append("file", state.convFiles[0].file);
			if ($("conv-direct").checked) data.append("direct", "true");
		}
		data.append("target_format", state.convTarget);
		if (!$("opt-quality").hidden) {
			data.append("quality", $("conv-quality").value);
		}
		const maxDim = $("conv-max-dim").value.trim();
		if (!$("opt-max-dim").hidden && maxDim) {
			data.append("max_dimension", maxDim);
		}
		submitRequest(
			isBatch ? "/api/v1/convert/batch" : "/api/v1/convert",
			data,
			$("conv-submit"),
			$("conv-result"),
			updateConvert,
		);
	});

	bindDropzone($("pdf-dropzone"), $("pdf-input"), (files) => {
		if (state.pdfMode === "split" || state.pdfMode === "compress") {
			state.pdfFiles.forEach(revokePreview);
			state.pdfFiles = [wrapFile(files[0])];
		} else {
			for (const file of files) state.pdfFiles.push(wrapFile(file));
		}
		updatePdf();
	});
	$("pdf-clear").addEventListener("click", () => {
		state.pdfFiles.forEach(revokePreview);
		state.pdfFiles = [];
		$("pdf-result").hidden = true;
		updatePdf();
	});
	bindChipGroup($("pdf-archive-pills"), "archive", (fmt) => {
		state.pdfArchive = fmt;
	});
	$("pdf-submit").addEventListener("click", () => {
		const mode = state.pdfMode;
		const data = new FormData();
		let endpoint = "/api/v1/pdf/merge";
		if (mode === "merge" || mode === "images") {
			endpoint =
				mode === "merge" ? "/api/v1/pdf/merge" : "/api/v1/pdf/from-images";
			for (const item of state.pdfFiles) data.append("files", item.file);
			const defaultName = mode === "merge" ? "merged.pdf" : "images.pdf";
			data.append(
				"output_name",
				$("pdf-output-name").value.trim() || defaultName,
			);
			const maxDim = $("pdf-max-dim").value.trim();
			if (mode === "images" && maxDim) data.append("max_dimension", maxDim);
		} else if (mode === "split") {
			endpoint = "/api/v1/pdf/split";
			data.append("file", state.pdfFiles[0].file);
			const pages = $("pdf-pages").value.trim();
			if (pages) data.append("pages", pages);
			data.append("archive_format", state.pdfArchive);
		} else {
			endpoint = "/api/v1/pdf/compress";
			data.append("file", state.pdfFiles[0].file);
			data.append("preset", state.pdfPreset);
		}
		submitRequest(endpoint, data, $("pdf-submit"), $("pdf-result"), updatePdf);
	});

	initLiquidRefractionMap();
	bindLiquidButtons();

	renderArchiveChips(
		$("conv-archive-pills"),
		DEFAULT_ARCHIVES,
		state.convArchive,
	);
	renderArchiveChips(
		$("pdf-archive-pills"),
		DEFAULT_ARCHIVES,
		state.pdfArchive,
	);

	fetch("/api/v1/formats")
		.then((response) => (response.ok ? response.json() : null))
		.then((data) => {
			if (data) {
				state.formats = data;
				const archives = data.archive_formats || DEFAULT_ARCHIVES;
				renderArchiveChips(
					$("conv-archive-pills"),
					archives,
					state.convArchive,
				);
				renderArchiveChips($("pdf-archive-pills"), archives, state.pdfArchive);
			}
			updateConvert();
		})
		.catch(() => {});
	loadLocale(localStorage.getItem("fc_locale") || "");
})();
