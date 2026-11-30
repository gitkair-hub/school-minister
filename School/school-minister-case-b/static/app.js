// Небольшие удобства для интерфейса. Сайт работает и без этого скрипта:
// все проверки (длина текста, обязательность причины, лимиты) дублируются на сервере.

// 1. Счётчик символов под текстом обращения
const textarea = document.querySelector("textarea[data-counter]");
if (textarea) {
  const counter = document.getElementById(textarea.dataset.counter);
  const update = () => { counter.textContent = textarea.value.length; };
  textarea.addEventListener("input", update);
  update();
}

const place = document.querySelector("[data-place-select]");
if (place) {
  const dormitory = document.querySelector("[data-dormitory-fields]");
  const schoolCategory = document.querySelector("[data-school-category]");
  const categoryChoice = schoolCategory.querySelector("input[name='category']");
  const floor = dormitory.querySelector("select[name='floor']");
  const map = document.querySelector("[data-place-map]");
  const room = document.getElementById("room");
  const sync = () => {
    const isDormitory = place.value === "dormitory";
    dormitory.hidden = !isDormitory;
    dormitory.disabled = !isDormitory;
    schoolCategory.hidden = isDormitory;
    schoolCategory.disabled = isDormitory;
    categoryChoice.required = !isDormitory;
    room.maxLength = Number(isDormitory ? room.dataset.dormMax : room.dataset.schoolMax);
    room.placeholder = isDormitory ? "Например, 19, 20" : "Например, 305";
    const destination = new URL(isDormitory ? map.dataset.dormitoryUrl : map.dataset.schoolUrl, location.href);
    if (isDormitory && floor.value) destination.searchParams.set("floor", floor.value);
    map.href = destination;
  };
  place.addEventListener("change", sync);
  floor.addEventListener("change", sync);
  sync();
}

// 2. Кнопка «Скопировать код» (показываем только если браузер умеет копировать)
document.querySelectorAll("[data-copy]").forEach((btn) => {
  if (!navigator.clipboard) return;
  btn.hidden = false;
  btn.addEventListener("click", async () => {
    const code = document.getElementById(btn.dataset.copy).textContent.trim();
    const feedback = document.getElementById("copy-feedback");
    try {
      await navigator.clipboard.writeText(code);
      feedback.textContent = "Код скопирован.";
    } catch {
      feedback.textContent = "Выделите код вручную или скачайте квитанцию.";
    }
  });
});

// 3. У модератора: поле причины становится обязательным, когда выбран статус «Отклонено»
document.querySelectorAll("select[data-reason-for]").forEach((select) => {
  const reason = document.getElementById(select.dataset.reasonFor);
  if (!reason) return;
  const update = () => { reason.required = select.value === "rejected"; };
  select.addEventListener("change", update);
  update();
});

// Формы работают и без JavaScript. При отправке блокируем повторное нажатие.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!form.matches("form[data-pending]")) return;
  const button = event.submitter || form.querySelector("button[type=submit]");
  const label = button?.querySelector("[data-button-label]");
  if (!label) return;
  if (button.disabled) {
    event.preventDefault();
    return;
  }
  label.dataset.idleText = label.textContent;
  label.textContent = form.dataset.pending;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
});

window.addEventListener("pageshow", () => {
  document.querySelectorAll("button[aria-busy='true']").forEach((button) => {
    const label = button.querySelector("[data-button-label]");
    label.textContent = label.dataset.idleText;
    button.disabled = false;
    button.removeAttribute("aria-busy");
  });
});

// details оставляет навигацию работоспособной без скриптов. Здесь добавляем закрытие снаружи и по Escape.
const headerPopups = Array.from(document.querySelectorAll("[data-header-popup]"));
document.addEventListener("click", (event) => {
  for (const popup of headerPopups) {
    if (popup.open && !popup.contains(event.target)) popup.open = false;
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const popup = headerPopups.find((item) => item.open);
  if (!popup) return;
  popup.open = false;
  popup.querySelector("summary").focus();
});

// Блоки остаются читаемыми до скролла. Наблюдатель запускает только короткую анимацию.
if ("IntersectionObserver" in window && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      entry.target.classList.add("is-revealed");
      observer.unobserve(entry.target);
    }
  }, { threshold: 0.2 });
  document.querySelectorAll(".reveal").forEach((item) => observer.observe(item));
}

const floorMap = document.querySelector("[data-floor-map]");
if (floorMap) {
  const toolbar = floorMap.querySelector("[data-map-toolbar]");
  const viewport = floorMap.querySelector("[data-map-viewport]");
  const selection = floorMap.querySelector("[data-map-selection]");
  const summary = floorMap.querySelector("[data-map-summary]");
  const clear = floorMap.querySelector("[data-map-clear]");
  const formLink = floorMap.querySelector("[data-map-form-link]");
  const formLabel = floorMap.querySelector("[data-map-form-label]");
  const initialLabel = formLabel.textContent;
  const formUrl = formLink.href;
  const zones = floorMap.querySelectorAll("[data-map-zone]");
  const zoomOut = toolbar.querySelector('[data-map-action="out"]');
  const zoomReset = toolbar.querySelector('[data-map-action="reset"]');
  const zoomIn = toolbar.querySelector('[data-map-action="in"]');
  const scales = [1, 1.5, 2, 3];
  let zoomIndex = 0;
  let lastRoom = null;
  const selected = new Set();

  function centerRoom(room) {
    const frame = viewport.getBoundingClientRect();
    const box = room.getBoundingClientRect();
    viewport.scrollLeft += box.left + box.width / 2 - frame.left - frame.width / 2;
  }

  function setZoom(nextIndex) {
    const center = (viewport.scrollLeft + viewport.clientWidth / 2) / viewport.scrollWidth;
    zoomIndex = Math.max(0, Math.min(scales.length - 1, nextIndex));
    viewport.dataset.zoom = scales[zoomIndex];
    zoomReset.textContent = `${scales[zoomIndex] * 100}%`;
    zoomOut.disabled = zoomIndex === 0;
    zoomIn.disabled = zoomIndex === scales.length - 1;
    if (lastRoom && zoomIndex > 0) {
      centerRoom(lastRoom);
    } else {
      viewport.scrollLeft = center * viewport.scrollWidth - viewport.clientWidth / 2;
    }
  }

  function renderSelection(changedZone) {
    const roomNumbers = [...selected].sort((a, b) => Number(a) - Number(b));
    for (const zone of zones) zone.setAttribute("aria-pressed", String(selected.has(zone.dataset.mapZone)));
    summary.hidden = roomNumbers.length === 0;
    const numbers = roomNumbers.join(", ");
    selection.textContent = roomNumbers.length ? `Выбрано (${roomNumbers.length}): ${numbers}` : "";
    if (changedZone && selected.has(changedZone.dataset.mapZone)) {
      selection.textContent += ` · ${changedZone.dataset.zoneName}`;
    }
    const destination = new URL(formUrl);
    for (const number of roomNumbers) destination.searchParams.append("room", number);
    if (roomNumbers.length) destination.hash = "appeal-title";
    formLink.href = destination.href;
    formLabel.textContent = roomNumbers.length ? "Написать про выбранные помещения" : initialLabel;
  }

  function toggleZone(zone) {
    const number = zone.dataset.mapZone;
    if (selected.has(number)) {
      selected.delete(number);
      if (lastRoom?.dataset.mapZone === number) lastRoom = null;
    } else {
      selected.add(number);
      lastRoom = viewport.querySelector(`[data-map-zone="${number}"]`);
      if (zoomIndex > 0) centerRoom(lastRoom);
    }
    renderSelection(zone);
  }

  for (const zone of zones) {
    zone.setAttribute("role", "button");
    zone.setAttribute("aria-pressed", "false");
    zone.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      toggleZone(zone);
    });
    zone.addEventListener("keydown", (event) => {
      if (event.key !== " ") return;
      event.preventDefault();
      if (!event.repeat) toggleZone(zone);
    });
  }
  clear.addEventListener("click", () => {
    selected.clear();
    lastRoom = null;
    renderSelection();
    formLink.focus();
  });
  zoomOut.addEventListener("click", () => setZoom(zoomIndex - 1));
  zoomReset.addEventListener("click", () => setZoom(0));
  zoomIn.addEventListener("click", () => setZoom(zoomIndex + 1));
  setZoom(0);
  toolbar.hidden = false;
}
