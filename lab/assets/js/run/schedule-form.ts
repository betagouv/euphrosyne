export function initRunScheduleForm() {
  document.querySelectorAll(".run-schedule-modal").forEach((element) => {
    const embargoInput = getEmbargoDateInput(element);
    const permanentEmbargoCheckbox = getPermanentEmbargoCheckbox(element);
    // The modal is only rendered with its form on the run change page.
    if (!embargoInput || !permanentEmbargoCheckbox) {
      return;
    }
    setEmbargoDateInputInitialValue(embargoInput);
    setEmbargoInputDisabled(embargoInput, permanentEmbargoCheckbox);

    permanentEmbargoCheckbox.addEventListener("change", () => {
      setEmbargoInputDisabled(embargoInput, permanentEmbargoCheckbox);
    });
  });
}

function setEmbargoInputDisabled(
  embargoInput: HTMLInputElement,
  permanentEmbargoCheckbox: HTMLInputElement,
) {
  embargoInput.disabled = permanentEmbargoCheckbox.checked;
}

function getPermanentEmbargoCheckbox(parentElement: Element) {
  return parentElement.querySelector<HTMLInputElement>("#id_permanent_embargo");
}

function getEmbargoDateInput(parentElement: Element) {
  return parentElement.querySelector<HTMLInputElement>("#id_embargo_date");
}

function setEmbargoDateInputInitialValue(embargoInput: HTMLInputElement) {
  const value = new Date();
  value.setDate(value.getDate() + 365 * 2);
  embargoInput.value = value.toISOString().split("T")[0];
}
