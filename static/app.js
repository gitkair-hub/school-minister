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
  const schoolFloor = document.getElementById("school-floor");
  const room = document.getElementById("room");
  const sync = () => {
    const isDormitory = place.value === "dormitory";
    dormitory.hidden = !isDormitory;
    dormitory.disabled = !isDormitory;
    schoolFloor.disabled = isDormitory;
    room.maxLength = Number(isDormitory ? room.dataset.dormitoryMax : room.dataset.schoolMax);
    schoolCategory.hidden = isDormitory;
    schoolCategory.disabled = isDormitory;
    categoryChoice.required = !isDormitory;
    const destination = new URL(isDormitory ? map.dataset.dormitoryUrl : map.dataset.schoolUrl, location.href);
    const selectedFloor = isDormitory ? floor.value : schoolFloor.value;
    if (selectedFloor) destination.searchParams.set("floor", selectedFloor);
    map.href = destination;
  };
  place.addEventListener("change", sync);
  floor.addEventListener("change", sync);
  schoolFloor.addEventListener("input", sync);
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
  const form = floorMap.querySelector("[data-map-form]");
  const toolbar = floorMap.querySelector("[data-map-toolbar]");
  const viewport = floorMap.querySelector("[data-map-viewport]");
  const summary = floorMap.querySelector("[data-map-summary]");
  const selection = floorMap.querySelector("[data-map-selection]");
  const clear = floorMap.querySelector("[data-map-clear]");
  const formButton = form.querySelector('button[type="submit"]');
  const formLabel = formButton.querySelector("[data-map-form-label]");
  const initialLabel = formLabel.textContent;
  const zones = [...viewport.querySelectorAll("[data-map-zone]")];
  const choices = new Map(
    [...form.querySelectorAll('input[name="room"]')].map((input) => [input.value, input]),
  );
  const zoomOut = toolbar.querySelector('[data-map-action="out"]');
  const zoomReset = toolbar.querySelector('[data-map-action="reset"]');
  const zoomIn = toolbar.querySelector('[data-map-action="in"]');
  const scales = [1, 1.5, 2, 3];
  let zoomIndex = 0;
  let lastRoom = null;

  function centerRoom(room) {
    const frame = viewport.getBoundingClientRect();
    const box = room.getBoundingClientRect();
    viewport.scrollLeft += box.left + box.width / 2 - frame.left - frame.width / 2;
    viewport.scrollTop += box.top + box.height / 2 - frame.top - frame.height / 2;
  }

  function setZoom(nextIndex) {
    const centerX = (viewport.scrollLeft + viewport.clientWidth / 2) / viewport.scrollWidth;
    const centerY = (viewport.scrollTop + viewport.clientHeight / 2) / viewport.scrollHeight;
    zoomIndex = Math.max(0, Math.min(scales.length - 1, nextIndex));
    viewport.dataset.zoom = scales[zoomIndex];
    zoomReset.textContent = `${scales[zoomIndex] * 100}%`;
    zoomOut.disabled = zoomIndex === 0;
    zoomIn.disabled = zoomIndex === scales.length - 1;
    if (zoomIndex === 0) {
      viewport.scrollTo(0, 0);
    } else if (lastRoom) {
      centerRoom(lastRoom);
    } else {
      viewport.scrollLeft = centerX * viewport.scrollWidth - viewport.clientWidth / 2;
      viewport.scrollTop = centerY * viewport.scrollHeight - viewport.clientHeight / 2;
    }
  }

  function renderSelection() {
    const numbers = [];
    for (const zone of zones) {
      const number = zone.dataset.mapZone;
      const selected = choices.get(number).checked;
      zone.setAttribute("aria-pressed", String(selected));
      if (selected) numbers.push(number);
    }
    summary.hidden = numbers.length === 0;
    selection.textContent = numbers.length ? `Выбрано (${numbers.length}): ${numbers.join(", ")}` : "";
    formLabel.textContent = numbers.length ? "Написать про выбранные помещения" : initialLabel;
  }

  form.addEventListener("change", (event) => {
    const input = event.target;
    if (input.checked) {
      lastRoom = zones.find((zone) => zone.dataset.mapZone === input.value);
      if (zoomIndex > 0) centerRoom(lastRoom);
    } else if (lastRoom?.dataset.mapZone === input.value) {
      lastRoom = null;
    }
    renderSelection();
  });

  for (const zone of zones) {
    zone.setAttribute("role", "button");
    const input = choices.get(zone.dataset.mapZone);
    zone.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      input.click();
    });
    zone.addEventListener("keydown", (event) => {
      if (event.key !== " ") return;
      event.preventDefault();
      if (!event.repeat) input.click();
    });
  }

  clear.addEventListener("click", () => {
    for (const input of choices.values()) input.checked = false;
    lastRoom = null;
    renderSelection();
    formButton.focus();
  });
  zoomOut.addEventListener("click", () => setZoom(zoomIndex - 1));
  zoomReset.addEventListener("click", () => setZoom(0));
  zoomIn.addEventListener("click", () => setZoom(zoomIndex + 1));
  window.addEventListener("pageshow", renderSelection);
  setZoom(0);
  toolbar.hidden = false;
  renderSelection();
}

const planPhotoLink = document.querySelector("[data-plan-photo-open]");
const planPhotoDialog = document.getElementById("plan-photo-dialog");
if (planPhotoLink && typeof planPhotoDialog?.showModal === "function") {
  const photoTemplate = planPhotoDialog.querySelector("template");
  planPhotoLink.setAttribute("aria-haspopup", "dialog");
  planPhotoLink.setAttribute("aria-controls", planPhotoDialog.id);

  planPhotoLink.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (photoTemplate.isConnected) photoTemplate.replaceWith(photoTemplate.content);
    planPhotoDialog.showModal();
  });

  planPhotoDialog.addEventListener("click", (event) => {
    if (event.target !== planPhotoDialog) return;
    const bounds = planPhotoDialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right
        || event.clientY < bounds.top || event.clientY > bounds.bottom) {
      planPhotoDialog.close();
    }
  });

  planPhotoDialog.addEventListener("close", () => planPhotoLink.focus({ preventScroll: true }));
}
