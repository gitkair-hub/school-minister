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
  const sync = () => {
    const isDormitory = place.value === "dormitory";
    dormitory.hidden = !isDormitory;
    dormitory.disabled = !isDormitory;
    schoolCategory.hidden = isDormitory;
    schoolCategory.disabled = isDormitory;
    categoryChoice.required = !isDormitory;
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
