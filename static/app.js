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

// 2. Кнопка «Скопировать код» (показываем только если браузер умеет копировать)
document.querySelectorAll("[data-copy]").forEach((btn) => {
  if (!navigator.clipboard) return;
  btn.hidden = false;
  btn.addEventListener("click", async () => {
    const code = document.getElementById(btn.dataset.copy).textContent.trim();
    await navigator.clipboard.writeText(code);
    btn.textContent = "Скопировано";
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

// 4. Защита от двойного нажатия «Отправить»: иначе получится два обращения и потратятся лимиты
const submitForm = document.getElementById("submit-form");
if (submitForm) {
  const button = submitForm.querySelector("button[type=submit]");
  submitForm.addEventListener("submit", () => { button.disabled = true; });
  // если ученик вернулся кнопкой «Назад», кнопка снова должна работать
  window.addEventListener("pageshow", () => { button.disabled = false; });
}
