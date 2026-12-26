(() => {
	const SVG_NS = "http://www.w3.org/2000/svg";
	const queryLang = new URLSearchParams(location.search).get("lang");
	const QUALITY_FMTS = new Set(["jpeg", "webp", "avif", "heic"]);
	const FORMAT_NAMES = {
		opus: "Opus",
		webp: "WebP",
		webm: "WebM",
		alac: "ALAC (.m4a)",
		wv: "WavPack",
		ogg: "Ogg Vorbis",
		md: "Markdown",
		m4a: "M4A (AAC)",
		h264: "H.264",
		hevc: "H.265 (HEVC)",
		mpeg4: "MPEG-4",
		aiff: "AIFF",
	};
	const formatName = (fmt) => FORMAT_NAMES[fmt] || fmt.toUpperCase();

	const LOSSLESS_AUDIO = new Set(["flac", "alac", "wav", "wv", "aiff"]);
	const PDF_DROP_HINTS = {
		merge: "drop_pdf_hint",
		images: "drop_images_hint",
		"images-out": "drop_images_out_hint",
		split: "drop_split_hint",
		compress: "drop_compress_hint",
	};

	const PDF_SUBMIT_LABELS = {
		merge: "btn_merge",
		images: "btn_images_pdf",
		"images-out": "btn_images_out",
		split: "btn_split",
		compress: "btn_compress",
	};
	const VALID_THEMES = new Set(["light", "dark"]);
	const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
	const THEME_OPTIONS = [
		["auto", "ic-auto-theme", "theme_auto"],
		["light", "ic-sun", "theme_light"],
		["dark", "ic-moon", "theme_dark"],
	];

	function readStore(key) {
		try {
			return localStorage.getItem(key);
		} catch {
			return null;
		}
	}
	function writeStore(key, val) {
		try {
			localStorage.setItem(key, val);
		} catch {}
	}
	function removeStore(key) {
		try {
			localStorage.removeItem(key);
		} catch {}
	}

	// Split, compress and image export work on the same single PDF.
	const pdfQueues = { merge: [], images: [], single: [] };
	const pdfQueue = (mode) => pdfQueues[mode] ?? pdfQueues.single;
	const state = {
		locale: "en",
		localeMode: queryLang || readStore("fc_locale") || "auto",
		themeMode: readStore("fc_theme") || "auto",
		pureBlack: readStore("fc_pure_black") === "true",
		ui: {},
		formats: {
			image_inputs: [],
			video_outputs: [],
			audio_outputs: [],
			documents: [],
			archive_formats: [],
		},
		convFiles: [],
		convTarget: null,
		convArchive: "tar.zst",
		pdfMode: "merge",
		get pdfFiles() {
			return pdfQueue(this.pdfMode);
		},
		pdfArchive: "tar.zst",
		pdfImageFormat: "png",
		pdfImageArchive: "zip",
		pdfPreset: "ebook",
	};
	if (state.themeMode === "amoled") {
		state.themeMode = "dark";
		state.pureBlack = true;
		writeStore("fc_theme", "dark");
		writeStore("fc_pure_black", "true");
	}
	let formatsReady = false;
	let formatsFailed = false;
	let quickTarget = null;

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

	function bindLiquidButtons() {
		const selector =
			".primary-pill, .drop-title, .glass-chip, .glass-icon-btn, .glass-icon-link, .dl-pill";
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

	function bindPhysicalMenuSwitches() {
		const rule = ".menu-switch[data-dragging] .menu-switch-thumb";
		let drag;
		document.addEventListener("pointerdown", (event) => {
			const track = event.target.closest(".menu-switch");
			if (!track || event.button !== 0) return;
			track.setPointerCapture(event.pointerId);
			drag = { track, id: event.pointerId, start: event.clientX, moved: false };
		});
		document.addEventListener("pointermove", (event) => {
			if (event.pointerId !== drag?.id) return;
			const dx = event.clientX - drag.start;
			if (!drag.moved && Math.abs(dx) < 3) return;
			drag.moved = true;
			drag.track.dataset.dragging = "true";
			drag.x = Math.max(0, Math.min(16, (state.pureBlack ? 16 : 0) + dx));
			setDynRule(rule, `--switch-x:${drag.x}px;--switch-scale:1.06`);
		});
		for (const name of ["pointerup", "pointercancel"]) {
			document.addEventListener(name, (event) => {
				if (event.pointerId !== drag?.id) return;
				const { track, moved, x } = drag;
				drag = null;
				delete track.dataset.dragging;
				setDynRule(rule, null);
				if (!moved || name === "pointercancel") return;
				// A drag can be followed by a click on this same switch.
				const stop = (click) => click.stopPropagation();
				track.addEventListener("click", stop, { once: true });
				setTimeout(() => track.removeEventListener("click", stop), 0);
				if (x > 8 !== state.pureBlack) track.closest("button").click();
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
		const unit = bytes < 1024 ? 0 : bytes < 1048576 ? 1 : 2;
		const amount = (bytes / 1024 ** unit).toLocaleString(state.locale, {
			maximumFractionDigits: unit,
		});
		return `${amount}\u00a0${t(["unit_b", "unit_kb", "unit_mb"][unit])}`;
	}

	function pageCount(n) {
		return t(n === 1 ? "one_page" : "pages_count", { n });
	}

	function guessExt(filename) {
		const dot = filename.lastIndexOf(".");
		if (dot === -1) return "";
		const ext = filename.slice(dot + 1).toLowerCase();
		return state.formats.aliases?.[ext] || ext;
	}

	function fileAlert(message = "") {
		const box = $("file-alert");
		box.hidden = !message;
		box.textContent = message;
	}
	function revokePreview(item) {
		item.controller?.abort();
		if (item.url) URL.revokeObjectURL(item.url);
	}
	function details(item) {
		const m = item.info;
		if (!m) return item.error || t("checking");
		const parts = [formatName(item.ext), formatBytes(item.file.size)];
		if (m.width && m.height) parts.push(`${m.width} × ${m.height}`);
		if (m.pages) parts.push(pageCount(m.pages));
		if (m.duration && m.duration < 86400)
			parts.push(
				new Date(m.duration * 1000)
					.toISOString()
					.slice(m.duration >= 3600 ? 11 : 14, m.duration < 1 ? 22 : 19),
			);
		for (const codec of [m.video_codec, m.audio_codec])
			if (codec && codec !== item.ext) parts.push(formatName(codec));
		if (m.sample_rate) parts.push(`${Number(m.sample_rate) / 1000} kHz`);
		if (m.channels === 1 || m.channels === 2)
			parts.push(t(m.channels === 1 ? "mono" : "stereo"));
		return parts.join("  ·  ");
	}
	function renderPreview(id, items) {
		const box = $(id);
		const item = items.length === 1 ? items[0] : null;
		if (item?.info && box.current === item) return;
		box.current = item?.info ? item : null;
		box.replaceChildren();
		box.hidden = true;
		if (!item?.info) return;
		const m = item.info;
		if (m.thumbnail) {
			const img = createElement("img", "preview-image");
			img.alt = item.file.name;
			img.src = m.thumbnail;
			box.append(img);
		} else if (m.kind === "audio" || m.kind === "video") {
			const player = createElement(m.kind, "player");
			player.controls = true;
			player.preload = "metadata";
			player.setAttribute("aria-label", item.file.name);
			player.addEventListener("error", () =>
				player.replaceWith(createElement("span", "drop-hint", t("preview_na"))),
			);
			item.url ||= URL.createObjectURL(item.file);
			player.src = item.url;
			box.append(player);
		} else return;
		box.hidden = false;
	}
	const checks = [];
	let running = 0;
	function pump() {
		while (checks.length && running < 2) {
			const item = checks.shift();
			if (item.controller.signal.aborted) continue;
			running++;
			inspect(item).finally(() => {
				running--;
				pump();
			});
		}
	}
	async function inspect(item) {
		const {
			file,
			controller: { signal },
		} = item;
		try {
			const form = new FormData();
			form.append("file", file);
			const response = await fetch(
				`/api/v1/inspect?lang=${encodeURIComponent(state.locale)}`,
				{ method: "POST", body: form, signal },
			);
			const data = await response.json().catch(() => null);
			if (!response.ok) item.error = data?.detail || t("format_unknown");
			else if (!data) {
				item.error = t("status_error", {
					status: response.status,
					detail: response.statusText || "",
				});
			} else {
				item.ext = data.source_format;
				item.info = data;
			}
		} catch (err) {
			if (!signal.aborted)
				item.error = t("network_error", { detail: String(err) });
		}
		if (signal.aborted) return;
		if (state.convFiles.includes(item)) {
			const mode = state.convFiles.length > 1 ? "merge" : "images-out";
			if (
				state.convFiles.every((x) => x.info?.kind === "pdf") &&
				!pdfQueue(mode).length
			) {
				moveToPdf(mode);
			} else updateConvert();
		} else if (state.pdfFiles.includes(item)) updatePdf();
	}
	function moveToPdf(mode) {
		const queue = pdfQueue(mode);
		if (queue.length) {
			fileAlert(t("pdf_move_hint"));
			return;
		}
		queue.push(...state.convFiles);
		state.convFiles = [];
		$("tab-pdf").click();
		document.querySelector(`[data-mode="${mode}"]`).click();
		resetExport();
		resetPdf();
	}
	function addFiles(files, pdf = false) {
		if (!formatsReady || !files.length) return;
		const list = pdf ? state.pdfFiles : state.convFiles;
		const single = list === pdfQueues.single;
		const { max_batch_files: count, max_file_size_mb: size } = state.formats;
		if (single && files.length > 1) {
			fileAlert(t("one_file"));
			return;
		}
		if (!single && files.length + list.length > count) {
			fileAlert(t("limit_batch", { n: count }));
			return;
		}
		if (files.some((file) => file.size > size * 1048576)) {
			fileAlert(t("limit_size", { n: size }));
			return;
		}
		fileAlert();
		if (single) for (const item of list.splice(0)) revokePreview(item);
		if (!pdf && !list.length) state.convTarget = quickTarget;
		quickTarget = null;
		for (const file of files) {
			const item = {
				file,
				ext: guessExt(file.name),
				controller: new AbortController(),
			};
			checks.push(item);
			list.push(item);
		}
		if (pdf) resetPdf();
		else resetExport();
		pump();
	}
	function preferredFormats(items) {
		const { kind } = items[0].info;
		if (kind === "image") return ["webp", "jpeg", "png", "avif", "pdf"];
		if (kind === "video")
			return ["mp4", "webm", "mkv", "opus", "mp3", "m4a", "gif"];
		if (kind === "audio") return ["opus", "flac", "mp3", "wav", "m4a"];
		return ["pdf", "docx", "xlsx", "pptx", "txt", "md", "csv", "epub"];
	}
	function commonTargets(items) {
		if (!items.every((i) => i.info && i.info.kind !== "pdf")) return [];
		const all = items[0].info.targets.filter((x) =>
			items.every((i) => i.info.targets.includes(x)),
		);
		return [
			...new Set([
				...preferredFormats(items).filter((x) => all.includes(x)),
				...all,
			]),
		];
	}
	function chooseFormat(fmt) {
		state.convTarget = fmt;
		resetExport();
	}
	function renderFormats(select, allowed, target) {
		select.replaceChildren();
		const formats = state.formats;
		const grouped = allowed.some(
			(x) => formats.video_outputs.includes(x) && x !== "gif",
		);
		if (grouped) {
			for (const kind of ["video", "audio"]) {
				const group = document.createElement("optgroup");
				group.label = t(`tech_${kind}`);
				for (const fmt of allowed.filter((x) =>
					formats[`${kind}_outputs`].includes(x),
				))
					group.append(new Option(formatName(fmt), fmt));
				if (group.children.length) select.append(group);
			}
		} else
			for (const fmt of allowed)
				select.append(new Option(formatName(fmt), fmt));
		select.disabled = !target;
		select.value = target || "";
		const chips = $("short-formats");
		chips.replaceChildren();
		chips.hidden = allowed.length < 3;
		if (chips.hidden) return;
		for (const fmt of allowed.slice(0, 4)) {
			const chip = createElement("button", "glass-chip", formatName(fmt));
			chip.classList.toggle("active", target === fmt);
			chip.setAttribute("aria-pressed", String(target === fmt));
			chip.addEventListener("click", () => {
				chooseFormat(fmt);
				chips.querySelector(".active")?.focus({ preventScroll: true });
			});
			chips.append(chip);
		}
	}
	function updateConvert() {
		const files = state.convFiles;
		const count = files.length;
		$("conv-settings").hidden = !count;
		$("conv-list-wrap").hidden = !count;
		$("shortcuts").hidden = !!count;
		$("conv-dropzone").classList.toggle("has-files", !!count);
		$("choose-label").textContent = formatsFailed
			? t("formats_error")
			: t(count ? "add_files" : "drop_title");
		$("conv-count").textContent = String(count);
		renderPreview("conv-preview", files);
		renderList($("conv-list"), files, false, null, (index) => {
			revokePreview(files[index]);
			files.splice(index, 1);
			resetExport();
		});
		if (!count) return;
		const formats = state.formats;
		const waiting = files.some((x) => !x.info && !x.error);
		const allowed = commonTargets(files);
		if (!waiting && state.convTarget === "swap-image")
			state.convTarget = allowed.includes("jpeg") ? "jpeg" : "png";
		if (!waiting && state.convTarget === "extract") {
			const audio = allowed.filter((fmt) =>
				formats.audio_outputs?.includes(fmt),
			);
			const compatible = audio.find((fmt) =>
				files.every((item) => item.info.copy_targets.includes(fmt)),
			);
			$("conv-copy").checked = !!compatible;
			state.convTarget = compatible || "opus";
			if (!audio.length && files.every((item) => item.info))
				fileAlert(t("no_sound"));
		}
		const target = allowed.includes(state.convTarget)
			? state.convTarget
			: allowed[0];
		if (!waiting) state.convTarget = target;
		renderFormats($("conv-formats"), allowed, target);
		const message = $("conv-no-match");
		message.hidden = Boolean(target);
		const allPdf = files.every((i) => i.info?.kind === "pdf");
		const isImage = files.every((i) => i.info?.kind === "image");
		const documents = files.every((i) => i.info?.kind === "document");
		const media = files.every((i) => ["audio", "video"].includes(i.info?.kind));
		$("assemble").hidden = !((isImage && count > 1) || allPdf);
		$("assemble").textContent = t(allPdf ? "open_pdf" : "pdf_move");
		if (!target)
			message.textContent = t(
				waiting
					? "checking"
					: allPdf
						? "no_pdf_conversion"
						: count > 1
							? "no_compatible"
							: "format_unknown",
			);
		const video = media && formats.video_outputs?.includes(target);
		const audio =
			media &&
			target &&
			target !== "gif" &&
			files.every((i) => i.info.has_audio);
		const canCopy =
			!!target &&
			media &&
			files.every((i) => i.info.copy_targets.includes(target));
		$("opt-copy").hidden = !canCopy;
		const copy = canCopy && $("conv-copy").checked;
		const codecs = formats.video_codecs?.[target] || [];
		$("opt-codec").hidden = copy || !video || codecs.length < 2;
		const codec = $("conv-codec");
		const preferred = codec.value;
		codec.replaceChildren(
			new Option(t("codec_auto"), "auto"),
			...codecs.map((c) => new Option(formatName(c), c)),
		);
		if (codecs.includes(preferred)) codec.value = preferred;
		$("opt-bitrate").hidden = copy || !audio || LOSSLESS_AUDIO.has(target);
		$("opt-sound").hidden = copy || !audio;
		$("opt-trim").hidden = copy || !media;
		const channels = $("conv-channels").value;
		const mono = channels
			? channels === "1"
			: files.some((i) => i.info?.channels === 1);
		const cap = ["opus", "mkv", "webm"].includes(target)
			? 256
			: target === "ogg"
				? 192
				: Infinity;
		for (const option of $("conv-bitrate").options) {
			option.disabled = option.hidden = mono && Number(option.value) > cap;
			if (option.disabled && option.selected) $("conv-bitrate").value = "";
		}
		const rate = $("conv-rate");
		const prev = rate.value;
		const rates = formats.sample_rates?.[target] || [];
		rate.replaceChildren(
			new Option(t("codec_auto"), ""),
			...rates.map((r) => new Option(String(r), String(r))),
		);
		if (rates.includes(Number(prev))) rate.value = prev;
		const webp = isImage && target === "webp";
		$("opt-lossless").hidden = !(webp || (target === "pdf" && documents));
		$("opt-lossless").querySelector("span").textContent = t(
			webp ? "webp_lossless" : "lossless",
		);
		const quality = $("conv-quality");
		if (quality.dataset.fmt !== target) {
			quality.dataset.fmt = target || "";
			quality.value = String(
				{ jpeg: 90, webp: 82, avif: 75, heic: 85 }[target] || 85,
			);
			$("conv-quality-out").textContent = quality.value;
		}
		$("opt-quality").hidden =
			copy ||
			(webp && $("conv-lossless").checked) ||
			!(QUALITY_FMTS.has(target) || (video && target !== "gif"));
		$("opt-max-dim").hidden = copy || !(video || isImage);
		$("opt-archive").hidden = count < 2 || !target;
		$("conv-advanced").hidden =
			!target ||
			!$("conv-advanced").querySelector(".expander-body > :not([hidden])");
		const hint = $("export-hint");
		const key = files.some((x) => x.ext === "gif")
			? "gif_hint"
			: canCopy && !copy
				? "media_hint"
				: LOSSLESS_AUDIO.has(target)
					? "lossless_hint"
					: null;
		hint.hidden = !key;
		if (key) hint.textContent = t(key);
		const btn = $("conv-submit");
		btn.disabled = !target || btn.ariaBusy === "true";
		if (btn.ariaBusy !== "true")
			btn.textContent = !target
				? t("btn_convert")
				: count > 1
					? t("btn_batch", { count })
					: t("btn_convert_to", { format: formatName(target) });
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
				btn.tabIndex = selected ? 0 : -1;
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
		const finishDrag = (event) => {
			if (drag?.id !== event.pointerId) return;
			const index = Math.round(drag.lastX / drag.segWidth);
			drag = null;
			delete container.dataset.dragging;
			setDynRule(ruleSel, null);
			// Passing over another tool must not change its queue.
			if (event.type === "pointerup")
				selectByIndex(Math.max(0, Math.min(buttons.length - 1, index)));
		};

		container.addEventListener("pointerdown", (event) => {
			if (event.button !== 0 || !event.isPrimary || drag) return;
			const rect = container.getBoundingClientRect();
			const index = buttons.indexOf(event.target.closest("button"));
			if (index < 0 || buttons[index].disabled) return;
			const segWidth = buttons[0].getBoundingClientRect().width;
			container.setPointerCapture(event.pointerId);
			drag = {
				id: event.pointerId,
				start: event.clientX,
				origin: index * segWidth,
				rect,
				segWidth,
				maxX: segWidth * (buttons.length - 1),
				lastX: index * segWidth,
				lastT: performance.now(),
				vx: 0,
				vy: 0,
				lastY: 0,
			};
		});
		container.addEventListener("pointermove", (event) => {
			if (drag?.id !== event.pointerId) return;
			const dx = event.clientX - drag.start;
			if (Math.abs(dx) < 4 && !container.dataset.dragging) return;
			container.dataset.dragging = "true";
			const now = performance.now();
			const rawX = drag.origin + dx;
			let x = rawX;
			if (rawX < 0) x = -rubberband(-rawX, drag.segWidth);
			else if (rawX > drag.maxX) {
				x = drag.maxX + rubberband(rawX - drag.maxX, drag.segWidth);
			}
			const dt = Math.max(8, now - drag.lastT);
			const instVx = (x - drag.lastX) / dt;
			const rawY = event.clientY - drag.rect.top - drag.rect.height / 2;
			const y = rubberband(rawY, drag.rect.height * 0.42, 0.22);
			const instVy = (y - drag.lastY) / dt;
			drag.vx = drag.vx * 0.55 + instVx * 0.45;
			drag.vy = drag.vy * 0.55 + instVy * 0.45;
			drag.lastX = x;
			drag.lastY = y;
			drag.lastT = now;

			if (!reduceMotion.matches) {
				const speed = Math.min(1, Math.abs(drag.vx) * 0.9);
				const sx = 1.05 + speed * 0.14;
				const sy = 1.07 - speed * 0.11;
				const rotate = Math.max(-7, Math.min(7, drag.vx * 20 + drag.vy * 8));
				const ca = Math.min(
					1,
					Math.abs(drag.vx) * 1.4 + Math.abs(drag.vy) * 0.5,
				);
				setDynRule(
					ruleSel,
					`--drag-x:${x.toFixed(1)}px;--drag-y:${y.toFixed(1)}px;--drag-r:${rotate.toFixed(2)}deg;--drag-sx:${sx.toFixed(3)};--drag-sy:${sy.toFixed(3)};--drag-ca:${ca.toFixed(3)};`,
				);
			}
		});
		for (const endEvt of ["pointerup", "pointercancel", "lostpointercapture"])
			container.addEventListener(endEvt, finishDrag);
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

	function setDropzonesDisabled(disabled) {
		for (const id of ["conv-dropzone", "pdf-dropzone"]) {
			const zone = $(id);
			if (disabled) zone.setAttribute("aria-disabled", "true");
			else zone.removeAttribute("aria-disabled");
		}
	}

	function bindDropzone(zone, input, onFiles) {
		zone.addEventListener("click", (event) => {
			if (!formatsReady) return;
			if (event.target !== input) input.click();
		});
		zone.addEventListener("keydown", (event) => {
			if (event.key === "Enter" || event.key === " ") {
				event.preventDefault();
				if (formatsReady) input.click();
			}
		});
		input.addEventListener("change", () => {
			if (formatsReady && input.files?.length) onFiles(Array.from(input.files));
			input.value = "";
		});
		for (const name of ["dragenter", "dragover"]) {
			zone.addEventListener(name, (event) => {
				event.preventDefault();
				if (formatsReady) zone.classList.add("drag-over");
			});
		}
		for (const name of ["dragleave", "drop"]) {
			zone.addEventListener(name, (event) => {
				event.preventDefault();
				zone.classList.remove("drag-over");
			});
		}
		zone.addEventListener("drop", (event) => {
			if (formatsReady && event.dataTransfer?.files?.length) {
				onFiles(Array.from(event.dataTransfer.files));
			}
		});
	}

	function startReorder(event, index, onMove) {
		if (
			event.button !== 0 ||
			!event.isPrimary ||
			event.target.closest("button")
		)
			return;
		if (event.pointerType === "touch" && !event.target.closest(".drag-handle"))
			return;
		const row = event.currentTarget;
		const list = row.parentElement;
		const rows = Array.from(list.children);
		const centers = rows.map((el) => el.offsetTop + el.offsetHeight / 2);
		const offset = event.clientY - row.getBoundingClientRect().top;
		const controller = new AbortController();
		const { signal } = controller;
		let y = event.clientY;
		let target = index;
		let frame;
		list.setPointerCapture(event.pointerId);

		function position() {
			const top = y - list.getBoundingClientRect().top - offset;
			const center = top + row.offsetHeight / 2;
			const next = centers.reduce(
				(best, point, i) =>
					Math.abs(point - center) < Math.abs(centers[best] - center)
						? i
						: best,
				0,
			);
			if (next !== target) {
				const sibling = list.children[next];
				list.insertBefore(row, next < target ? sibling : sibling.nextSibling);
				target = next;
			}
			const clamped = Math.max(
				0,
				Math.min(top, list.offsetHeight - row.offsetHeight),
			);
			setDynRule(".dragging-file", `--row-y:${clamped - row.offsetTop}px`);
		}
		function scroll() {
			const edge =
				document.querySelector(".glass-header").getBoundingClientRect().bottom +
				44;
			const speed = Math.min(0, y - edge) + Math.max(0, y - innerHeight + 56);
			if (!speed) return;
			const before = scrollY;
			window.scrollBy(
				0,
				Math.sign(speed) * Math.min(16, Math.ceil(Math.abs(speed) / 4)),
			);
			if (scrollY !== before) {
				position();
				frame = requestAnimationFrame(scroll);
			}
		}
		function finish(commit) {
			controller.abort();
			cancelAnimationFrame(frame);
			if (list.hasPointerCapture(event.pointerId))
				list.releasePointerCapture(event.pointerId);
			if (!row.classList.contains("dragging-file")) return;
			row.classList.remove("dragging-file");
			setDynRule(".dragging-file", null);
			if (!row.isConnected) return;
			if (commit && target !== index) onMove(index, target - index);
			else updatePdf();
		}
		list.addEventListener(
			"pointermove",
			(move) => {
				if (move.pointerId !== event.pointerId) return;
				y = move.clientY;
				if (
					Math.abs(y - event.clientY) < 4 &&
					!row.classList.contains("dragging-file")
				)
					return;
				row.classList.add("dragging-file");
				position();
				cancelAnimationFrame(frame);
				frame = requestAnimationFrame(scroll);
			},
			{ signal },
		);
		for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
			list.addEventListener(
				type,
				(end) => {
					if (end.pointerId === event.pointerId) finish(type === "pointerup");
				},
				{ signal },
			);
		}
		document.addEventListener(
			"keydown",
			(key) => {
				if (key.key === "Escape") finish(false);
			},
			{ signal },
		);
		window.addEventListener("blur", () => finish(false), { signal });
	}

	function renderList(listEl, items, reorderable, onMove, onRemove) {
		// Inspection may finish while the user is moving a file.
		if (
			listEl.childElementCount === items.length &&
			listEl.querySelector(".dragging-file")
		)
			return;
		listEl.textContent = "";
		items.forEach((item, index) => {
			const row = createElement("li", "file-row");
			if (reorderable && items.length > 1) {
				row.classList.add("reorderable");
				const handle = createElement("span", "drag-handle");
				handle.title = t("reorder_files");
				handle.append(createSvgIcon("ic-grip"));
				row.append(handle);
				row.addEventListener("pointerdown", (event) =>
					startReorder(event, index, onMove),
				);
			}
			if (item.info?.thumbnail) {
				const img = createElement("img", "thumb");
				img.draggable = false;
				img.src = item.info.thumbnail;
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
				createElement(
					"span",
					"file-size",
					listEl.id === "pdf-list" &&
						item.info &&
						item.info.kind !== (state.pdfMode === "images" ? "image" : "pdf")
						? t("wrong_input")
						: details(item),
				),
			);

			const actions = createElement("div", "row-actions");
			if (reorderable && items.length > 1) {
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
					btn.addEventListener("click", () => {
						onMove(index, delta);
						const actions =
							listEl.children[index + delta].querySelector(".row-actions");
						const same = actions.children[delta < 0 ? 0 : 1];
						(same.disabled
							? actions.querySelector("button:enabled")
							: same
						).focus({ preventScroll: true });
					});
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

			row.classList.toggle("bad", Boolean(item.error));
			row.append(meta, actions);
			listEl.append(row);
		});
	}

	function resetExport() {
		clearResult($("conv-result"));
		$("conv-copy").checked = false;
		$("conv-bitrate").value = "";
		$("conv-codec").value = "auto";
		$("conv-lossless").checked = false;
		$("conv-rate").value = "";
		$("conv-channels").value = "";
		if (!state.convFiles.length) {
			for (const field of ["conv-start", "conv-end"]) $(field).value = "";
			state.convTarget = null;
			$("conv-advanced").open = false;
			$("conv-max-dim").value = "";
		}
		updateConvert();
	}

	function resetPdf() {
		clearResult($("pdf-result"));
		updatePdf();
	}

	function updatePdf() {
		const mode = state.pdfMode;
		const single = state.pdfFiles === pdfQueues.single;
		$("pdf-input").multiple = !single;
		$("pdf-input").accept =
			mode === "images" ? "image/*" : ".pdf,application/pdf";
		$("pdf-drop-hint").textContent = t(PDF_DROP_HINTS[mode]);
		$("pdf-heading").textContent = t(PDF_SUBMIT_LABELS[mode]);
		$("pdf-opt-name-wrap").hidden = single;
		$("pdf-opt-max-dim").hidden = mode !== "images";
		$("pdf-opt-split").hidden = mode !== "split";
		$("pdf-opt-images").hidden = mode !== "images-out";
		$("pdf-opt-compress").hidden = mode !== "compress";
		$("pdf-image-quality-wrap").hidden = !["jpeg", "webp", "avif"].includes(
			state.pdfImageFormat,
		);
		$("pdf-preset-desc").textContent = t(`preset_${state.pdfPreset}_desc`);
		if (mode === "merge" && $("pdf-output-name").value === "images.pdf") {
			$("pdf-output-name").value = "merged.pdf";
		}
		if (mode === "images" && $("pdf-output-name").value === "merged.pdf") {
			$("pdf-output-name").value = "images.pdf";
		}

		const count = state.pdfFiles.length;
		renderPreview("pdf-preview", state.pdfFiles);
		$("pdf-dropzone").classList.toggle("has-files", !!count);
		$("pdf-choose-label").textContent = formatsFailed
			? t("formats_error")
			: t(
					single
						? count
							? "replace_file"
							: "choose_pdf"
						: count
							? "add_files"
							: "drop_title",
				);
		const invalid = state.pdfFiles.some(
			(i) => !i.info || i.info.kind !== (mode === "images" ? "image" : "pdf"),
		);
		$("pdf-list-wrap").hidden = count === 0;
		$("pdf-list-label").textContent = t(
			$("pdf-modes").querySelector(".active span").dataset.i18n,
		);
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
				resetPdf();
			},
			(index) => {
				revokePreview(state.pdfFiles[index]);
				state.pdfFiles.splice(index, 1);
				resetPdf();
			},
		);
		if ($("pdf-submit").ariaBusy !== "true")
			$("pdf-submit").textContent = t(PDF_SUBMIT_LABELS[mode]);
		$("pdf-submit").disabled =
			invalid ||
			$("pdf-submit").ariaBusy === "true" ||
			count < (mode === "merge" ? 2 : 1);
	}

	function showResult(box, payload, ms, inputCount) {
		const { filename, size_bytes: sizeBytes, download_url: url } = payload;
		const originalBytes = payload.extra?.original_size_bytes;
		box.hidden = false;
		box.className = "result ok";
		box.textContent = "";

		const top = createElement("div", "result-top");
		const info = createElement("div", "result-info");
		const metrics = createElement("div", "result-metrics");
		info.append(createElement("span", "result-name", filename));
		const sizes = createElement("dl", "result-sizes");
		if (originalBytes)
			sizes.append(
				createElement(
					"dt",
					"",
					inputCount > 1
						? t("input_total", { n: inputCount })
						: t("input_size"),
				),
				createElement("dd", "", formatBytes(originalBytes)),
			);
		sizes.append(
			createElement(
				"dt",
				"",
				t(payload.extra?.input_count ? "output_pdf" : "output_size"),
			),
			createElement("dd", "", formatBytes(sizeBytes)),
		);

		if (originalBytes) {
			const pct = Math.round((1 - sizeBytes / originalBytes) * 1000) / 10;
			if (pct !== 0) {
				const badgeText = t(pct > 0 ? "result_saved" : "result_larger", {
					percent: Math.abs(pct).toLocaleString(state.locale),
				});
				metrics.append(createElement("span", "delta-badge", badgeText));
			}
		}
		const pages = payload.extra?.page_count;
		if (pages) metrics.append(createElement("span", "", pageCount(pages)));
		else if (ms)
			metrics.append(createElement("span", "", t("result_time", { ms })));

		info.append(sizes, metrics);
		let safeHref = "";
		try {
			const parsed = new URL(url, location.origin);
			if (
				parsed.origin === location.origin &&
				(parsed.protocol === "http:" || parsed.protocol === "https:")
			) {
				safeHref = parsed.pathname + parsed.search + parsed.hash;
			}
		} catch {}
		const link = createElement("a", "dl-pill");
		if (safeHref) link.href = safeHref;
		else link.setAttribute("aria-disabled", "true");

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

	const pending = new Map();
	function clearResult(box) {
		pending.get(box)?.abort();
		box.hidden = true;
	}

	async function submitRequest(endpoint, data, btn, box, refresh) {
		clearResult(box);
		const controller = new AbortController();
		pending.set(box, controller);
		btn.disabled = true;
		btn.ariaBusy = "true";
		btn.textContent = t("btn_converting");
		try {
			const response = await fetch(
				`${endpoint}?lang=${encodeURIComponent(state.locale)}`,
				{ method: "POST", body: data, signal: controller.signal },
			);
			const ms = response.headers.get("x-process-time-ms");
			if (!response.ok) {
				const err = await response.json().catch(() => null);
				if (controller.signal.aborted) return;
				showError(
					box,
					t("status_error", {
						status: response.status,
						detail: Array.isArray(err?.detail)
							? err.detail.map((e) => e.msg).join(". ")
							: err?.detail ||
								(err ? JSON.stringify(err) : response.statusText || ""),
					}),
				);
				return;
			}
			const payload = await response.json().catch(() => null);
			if (controller.signal.aborted) return;
			if (!payload) {
				showError(
					box,
					t("status_error", {
						status: response.status,
						detail: response.statusText || "",
					}),
				);
				return;
			}
			saveRecent([
				{
					id: payload.file_id,
					name: payload.filename,
					size: payload.size_bytes,
					expires: payload.expires_at,
				},
				...recent(),
			]);
			showResult(box, payload, ms, data.getAll("files").length);
			box.append(
				createElement(
					"span",
					"file-size",
					t("export_note", { time: timeOf(payload.expires_at) }),
				),
			);
			if (window.innerWidth <= 880) box.scrollIntoView({ block: "nearest" });
		} catch (err) {
			if (!controller.signal.aborted)
				showError(box, t("network_error", { detail: String(err) }));
		} finally {
			if (pending.get(box) === controller) {
				pending.delete(box);
				btn.ariaBusy = "false";
				refresh();
			}
		}
	}

	function setMenuOpen(menuId, btnId, open, restoreFocus = false) {
		const menu = $(menuId);
		const btn = $(btnId);
		if (!open && restoreFocus && menu.contains(document.activeElement)) {
			btn.focus({ preventScroll: true });
		}
		menu.hidden = !open;
		btn.setAttribute("aria-expanded", String(open));
	}

	function closeMenus(restoreFocus = false) {
		setMenuOpen("lang-menu", "lang-btn", false, restoreFocus);
		setMenuOpen("theme-menu", "theme-toggle", false, restoreFocus);
	}

	function applyTheme(mode) {
		state.themeMode = VALID_THEMES.has(mode) ? mode : "auto";
		const effectiveDark =
			state.themeMode === "dark" ||
			(state.themeMode === "auto" && systemDark.matches);
		if (state.themeMode === "auto" && !(effectiveDark && state.pureBlack)) {
			delete document.documentElement.dataset.theme;
			removeStore("fc_theme");
		} else if (effectiveDark && state.pureBlack) {
			document.documentElement.dataset.theme = "amoled";
			if (state.themeMode === "auto") removeStore("fc_theme");
			else writeStore("fc_theme", state.themeMode);
		} else {
			document.documentElement.dataset.theme = state.themeMode;
			writeStore("fc_theme", state.themeMode);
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
				closeMenus(true);
			});
			menu.append(item);
		}
		const effectiveDark =
			state.themeMode === "dark" ||
			(state.themeMode === "auto" && systemDark.matches);
		if (effectiveDark) {
			const item = createElement("button", "menu-item menu-toggle-item");
			item.type = "button";
			item.setAttribute("role", "menuitemcheckbox");
			item.setAttribute("aria-checked", String(state.pureBlack));
			const label = createElement("span", "menu-item-label");
			label.append(
				createSvgIcon("ic-contrast", "icon icon-sm"),
				createElement("span", "", t("theme_pure_black")),
			);
			const track = createElement(
				"span",
				`menu-switch${state.pureBlack ? " active" : ""}`,
			);
			track.append(createElement("span", "menu-switch-thumb"));
			item.append(label, track);
			const togglePureBlack = () => {
				state.pureBlack = !state.pureBlack;
				writeStore("fc_pure_black", String(state.pureBlack));
				applyTheme(state.themeMode);
			};
			item.addEventListener("click", togglePureBlack);
			menu.append(createElement("div", "menu-divider"), item);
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
					removeStore("fc_locale");
					closeMenus(true);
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
						writeStore("fc_locale", code);
						closeMenus(true);
						loadLocale(code);
					},
				),
			);
		}
	}

	let localeController = null;
	async function loadLocale(requested) {
		localeController?.abort();
		const controller = new AbortController();
		localeController = controller;
		const query = requested ? `?lang=${encodeURIComponent(requested)}` : "";
		let data;
		try {
			const response = await fetch(`/api/v1/i18n${query}`, {
				signal: controller.signal,
			});
			if (!response.ok) return;
			data = await response.json().catch(() => null);
		} catch {
			return;
		}
		if (controller.signal.aborted || !data) return;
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
		$("history-btn").ariaLabel = $("history-btn").title = t("history");
		$("close-history").ariaLabel = t("close");
		$("shortcuts").ariaLabel = t("quick_title");
		for (const btn of $("pdf-modes").querySelectorAll("button")) {
			btn.ariaLabel = btn.title = btn.querySelector("span").textContent;
		}
		$("pdf-image-formats").ariaLabel = t("label_image_format");
		$("pdf-presets").ariaLabel = t("label_preset");
		$("short-formats").ariaLabel = t("quick_formats");
		const apiLink = document.querySelector(".header-actions .glass-icon-link");
		if (apiLink) apiLink.ariaLabel = apiLink.title = t("swagger_link");
		for (const id of [
			"conv-archive-pills",
			"pdf-archive-pills",
			"pdf-image-archive-pills",
		]) {
			$(id).ariaLabel = t("label_archive");
		}
		$("main-tabs").ariaLabel = `${t("tab_convert")} / ${t("tab_pdf")}`;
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
	systemDark.addEventListener("change", () => {
		if (state.themeMode === "auto") applyTheme("auto");
	});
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
		if (
			!event
				.composedPath()
				.some((node) => node.classList?.contains("menu-wrap"))
		)
			closeMenus();
	});
	document.addEventListener("keydown", (event) => {
		if (event.key === "Escape") closeMenus(true);
	});

	const clearConvAccept = () => $("conv-input").removeAttribute("accept");
	bindGlassSegmented($("main-tabs"), "tab", (tab) => {
		fileAlert();
		quickTarget = null;
		clearConvAccept();
		$("panel-convert").hidden = tab !== "convert";
		$("panel-pdf").hidden = tab !== "pdf";
		if (tab === "pdf") $("conv-preview").querySelector(".player")?.pause();
		window.scrollTo(0, 0);
	});
	$("conv-formats").addEventListener("change", () => {
		chooseFormat($("conv-formats").value);
	});
	$("conv-copy").addEventListener("change", updateConvert);
	$("conv-channels").addEventListener("change", updateConvert);
	bindGlassSegmented($("pdf-modes"), "mode", (mode) => {
		fileAlert();
		const next = pdfQueue(mode);
		const previous = state.pdfFiles;
		if (
			!next.length &&
			previous.length === 1 &&
			previous !== pdfQueues.images &&
			next !== pdfQueues.images
		)
			next.push(previous.pop());
		state.pdfMode = mode;
		resetPdf();
	});
	bindGlassSegmented($("pdf-presets"), "preset", (preset) => {
		state.pdfPreset = preset;
		resetPdf();
	});
	bindGlassSegmented($("pdf-image-formats"), "format", (format) => {
		state.pdfImageFormat = format;
		resetPdf();
	});

	setDropzonesDisabled(true);
	bindDropzone($("conv-dropzone"), $("conv-input"), (files) => addFiles(files));
	bindDropzone($("pdf-dropzone"), $("pdf-input"), (files) =>
		addFiles(files, true),
	);
	$("conv-input").addEventListener("change", clearConvAccept);
	$("conv-input").addEventListener("cancel", () => {
		quickTarget = null;
		clearConvAccept();
	});
	$("conv-dropzone").addEventListener(
		"click",
		(event) => {
			if (event.target !== $("conv-input")) {
				quickTarget = null;
				clearConvAccept();
			}
		},
		true,
	);
	$("shortcuts").addEventListener("click", (event) => {
		if (!formatsReady) return;
		const type = event.target.closest("[data-quick]")?.dataset.quick;
		if (!type) return;
		if (type === "merge") {
			$("tab-pdf").click();
			document.querySelector('[data-mode="merge"]').click();
			$("pdf-input").click();
			return;
		}
		quickTarget = { image: "swap-image", audio: "extract", doc: "pdf" }[type];
		const input = $("conv-input");
		input.accept =
			type === "image"
				? "image/png,image/jpeg"
				: type === "audio"
					? "video/*,audio/*,.mkv,.opus,.wv,.mka"
					: (state.formats.documents || []).map((x) => `.${x}`).join(",");
		input.click();
	});
	$("assemble").addEventListener("click", () =>
		moveToPdf(
			state.convFiles[0].info.kind === "image"
				? "images"
				: state.convFiles.length > 1
					? "merge"
					: "images-out",
		),
	);
	document.addEventListener("paste", (event) => {
		if (
			!formatsReady ||
			$("history").open ||
			!event.clipboardData?.files.length
		)
			return;
		event.preventDefault();
		addFiles([...event.clipboardData.files], $("panel-convert").hidden);
	});
	for (const evt of ["dragover", "drop"])
		document.addEventListener(evt, (event) => {
			if (!event.dataTransfer?.types.includes("Files")) return;
			event.preventDefault();
			if (
				evt === "drop" &&
				!event.target.closest(".dropzone") &&
				!$("history").open
			)
				addFiles([...event.dataTransfer.files], $("panel-convert").hidden);
		});
	for (const key of ["conv", "pdf"]) {
		const clear = () => clearResult($(`${key}-result`));
		$(`${key}-submit`).closest("aside").addEventListener("input", clear);
		$(`${key}-submit`)
			.closest("aside")
			.addEventListener("click", (event) => {
				if (event.target.closest("[data-archive]")) clear();
			});
	}
	$("conv-lossless").addEventListener("change", updateConvert);
	const recentKey = "fc_recent";
	saveRecent(recent());
	function recent() {
		try {
			return JSON.parse(readStore(recentKey) || "[]").filter(
				(x) =>
					/^[a-f0-9]{32}$/.test(x.id) && Date.parse(x.expires) > Date.now(),
			);
		} catch {
			return [];
		}
	}
	function saveRecent(entries) {
		writeStore(recentKey, JSON.stringify(entries.slice(0, 20)));
	}
	function timeOf(timestamp) {
		return new Date(timestamp).toLocaleTimeString(state.locale, {
			hour: "2-digit",
			minute: "2-digit",
		});
	}
	$("history-btn").addEventListener("click", () => {
		closeMenus();
		const list = $("recent-list");
		list.replaceChildren();
		const entries = recent();
		saveRecent(entries);
		$("recent-empty").hidden = entries.length > 0;
		$("history").showModal();
		for (const entry of entries) {
			const row = createElement("li", "file-row");
			const meta = createElement("div", "file-meta");
			meta.append(
				createElement("span", "file-name", entry.name),
				createElement(
					"span",
					"file-size",
					formatBytes(entry.size) +
						" · " +
						t("expires", { time: timeOf(entry.expires) }),
				),
			);
			const link = createElement("a", "glass-icon-link");
			link.href = `/api/v1/files/${entry.id}`;
			link.ariaLabel = `${t("btn_download")} ${entry.name}`;
			link.append(createSvgIcon("ic-download"));
			row.append(meta, link);
			list.append(row);
			fetch(`${link.href}/meta`)
				.then((response) => {
					if ([404, 410].includes(response.status)) {
						row.remove();
						saveRecent(recent().filter((x) => x.id !== entry.id));
						$("recent-empty").hidden = !!list.childElementCount;
					}
				})
				.catch(() => {});
		}
	});
	$("close-history").addEventListener("click", () => $("history").close());
	$("history").addEventListener("click", (event) => {
		const dialog = $("history");
		if (event.target !== dialog) return;
		const rect = dialog.getBoundingClientRect();
		const outside =
			event.clientX < rect.left ||
			event.clientX > rect.right ||
			event.clientY < rect.top ||
			event.clientY > rect.bottom;
		if (outside) dialog.close();
	});

	$("conv-clear").addEventListener("click", () => {
		fileAlert();
		state.convFiles.forEach(revokePreview);
		state.convFiles = [];
		resetExport();
	});
	bindChipGroup($("conv-archive-pills"), "archive", (fmt) => {
		state.convArchive = fmt;
	});
	$("conv-quality").addEventListener("input", () => {
		$("conv-quality-out").textContent = $("conv-quality").value;
	});
	function checkField(field) {
		if (field.checkValidity()) return true;
		const advanced = field.closest("#conv-advanced");
		if (advanced) advanced.open = true;
		field.reportValidity();
		return false;
	}

	$("conv-submit").addEventListener("click", () => {
		if (!$("opt-max-dim").hidden && !checkField($("conv-max-dim"))) return;
		const isBatch = state.convFiles.length >= 2;
		const data = new FormData();
		if (isBatch) {
			for (const item of state.convFiles) data.append("files", item.file);
			data.append("archive_format", state.convArchive);
		} else {
			data.append("file", state.convFiles[0].file);
		}
		data.append("target_format", state.convTarget);
		if (!$("opt-sound").hidden) {
			if ($("conv-rate").value)
				data.append("sample_rate", $("conv-rate").value);
			if ($("conv-channels").value)
				data.append("audio_channels", $("conv-channels").value);
		}
		if (!$("opt-trim").hidden) {
			const start = $("conv-start"),
				end = $("conv-end");
			if (!checkField(start) || !checkField(end)) return;
			const a = Number(start.value),
				b = end.value ? Number(end.value) : null;
			if (
				(b !== null && b <= a) ||
				state.convFiles.some(
					(i) =>
						i.info.duration && (a >= i.info.duration || b > i.info.duration),
				)
			) {
				showError($("conv-result"), t("trim_error"));
				return;
			}
			if (start.value) data.append("start_seconds", start.value);
			if (end.value) data.append("end_seconds", end.value);
		}
		if (!$("opt-copy").hidden && $("conv-copy").checked)
			data.append("stream_copy", "true");
		if (!$("opt-lossless").hidden && $("conv-lossless").checked)
			data.append("lossless", "true");
		if (!$("opt-bitrate").hidden && $("conv-bitrate").value)
			data.append("audio_bitrate", $("conv-bitrate").value);
		if (!$("opt-codec").hidden)
			data.append("video_codec", $("conv-codec").value);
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

	$("pdf-clear").addEventListener("click", () => {
		fileAlert();
		state.pdfFiles.forEach(revokePreview);
		state.pdfFiles.length = 0;
		resetPdf();
	});
	bindChipGroup($("pdf-archive-pills"), "archive", (fmt) => {
		state.pdfArchive = fmt;
	});
	bindChipGroup($("pdf-image-archive-pills"), "archive", (fmt) => {
		state.pdfImageArchive = fmt;
	});
	$("pdf-submit").addEventListener("click", () => {
		const mode = state.pdfMode;
		if (mode === "images" && !$("pdf-max-dim").reportValidity()) return;
		if (mode === "images-out" && !$("pdf-image-max-dim").reportValidity())
			return;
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
		} else if (mode === "images-out") {
			endpoint = "/api/v1/pdf/to-images";
			data.append("file", state.pdfFiles[0].file);
			data.append("target_format", state.pdfImageFormat);
			const imagePages = $("pdf-image-pages").value.trim();
			if (imagePages) data.append("pages", imagePages);
			data.append("quality", $("pdf-image-quality").value);
			const imageMaxDim = $("pdf-image-max-dim").value.trim();
			if (imageMaxDim) data.append("max_dimension", imageMaxDim);
			data.append("archive_format", state.pdfImageArchive);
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

	bindLiquidButtons();
	bindPhysicalMenuSwitches();

	$("pdf-image-quality").addEventListener("input", () => {
		$("pdf-image-quality-out").textContent = $("pdf-image-quality").value;
	});

	fetch("/api/v1/formats")
		.then((response) => (response.ok ? response.json() : null))
		.then((data) => {
			if (!data) throw new Error();
			state.formats = data;
			formatsReady = true;
			formatsFailed = false;
			setDropzonesDisabled(false);
			$("tech-images").textContent =
				data.image_inputs.map(formatName).join(", ") +
				" → " +
				[...data.image_outputs, "pdf"].map(formatName).join(", ");
			updatePdf();
			$("tech-documents").textContent = data.documents
				.map(formatName)
				.join(", ");
			$("tech-audio").textContent =
				data.audio_inputs.map(formatName).join(", ") +
				" → " +
				data.audio_outputs.map(formatName).join(", ");
			$("tech-video").textContent =
				data.video_inputs.map(formatName).join(", ") +
				" → " +
				data.video_outputs.map(formatName).join(", ");
			const archives = data.archive_formats;
			renderArchiveChips($("conv-archive-pills"), archives, state.convArchive);
			renderArchiveChips($("pdf-archive-pills"), archives, state.pdfArchive);
			renderArchiveChips(
				$("pdf-image-archive-pills"),
				archives,
				state.pdfImageArchive,
			);
			updateConvert();
		})
		.catch(() => {
			formatsReady = false;
			formatsFailed = true;
			setDropzonesDisabled(true);
			$("choose-label").textContent = t("formats_error");
			$("pdf-choose-label").textContent = t("formats_error");
		});
	loadLocale(state.localeMode === "auto" ? "" : state.localeMode);
})();
