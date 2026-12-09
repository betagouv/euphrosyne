import { initRunScheduleForm } from "../run/schedule-form";

describe("initRunScheduleForm", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("does not fail when the modal has no schedule fields", () => {
    // Run add page: empty modal and the main form's own embargo_date field.
    document.body.innerHTML = `
      <dialog class="run-schedule-modal"></dialog>
      <input type="date" id="id_embargo_date" value="2030-01-01">
    `;

    expect(() => initRunScheduleForm()).not.toThrow();
    expect(
      document.querySelector<HTMLInputElement>("#id_embargo_date")!.value,
    ).toBe("2030-01-01");
  });

  it("sets the default embargo date and toggles it with permanent embargo", () => {
    document.body.innerHTML = `
      <dialog class="run-schedule-modal">
        <input type="date" id="id_embargo_date">
        <input type="checkbox" id="id_permanent_embargo">
      </dialog>
    `;
    const embargoInput =
      document.querySelector<HTMLInputElement>("#id_embargo_date")!;
    const checkbox = document.querySelector<HTMLInputElement>(
      "#id_permanent_embargo",
    )!;

    initRunScheduleForm();

    const expected = new Date();
    expected.setDate(expected.getDate() + 365 * 2);
    expect(embargoInput.value).toBe(expected.toISOString().split("T")[0]);
    expect(embargoInput.disabled).toBe(false);

    checkbox.checked = true;
    checkbox.dispatchEvent(new Event("change"));
    expect(embargoInput.disabled).toBe(true);
  });
});
