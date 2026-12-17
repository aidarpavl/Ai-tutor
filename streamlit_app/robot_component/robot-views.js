(() => {
  const image = document.getElementById("robotImage");
  const imageFolder = new URL("robot-images/", document.currentScript.src);
  const toggle = document.getElementById("v360btn");
  const controls = document.getElementById("v360ui");
  const slider = document.getElementById("v360slider");
  const buttons = Array.from(controls.querySelectorAll("[data-view]"));
  const views = buttons.map(button => button.dataset.view);
  const portraits = {idle: "ready", listen: "listen", think: "think", speak: "speak"};
  let viewing = !toggle;
  let selectedView = 0;
  let state = "idle";
  let celebrationTimer;
  let speechFrame;

  const mouth = robotMouth(image, new URL("speak.webp", imageFolder).href, new URL("speak-closed.webp", imageFolder).href);

  function display() {
    const frontal = !viewing && (state === "idle" || state === "speak");
    let level = 0, shape = [0.5, 0];
    if (state === "speak") {
      if (speech.audio) { level = speech.audio.mouthLevel(); shape = speech.audio.mouthShape(); }
      else { const v = lips.sample(); level = v[0]; shape = [v[1], v[2]]; }
    }
    const drawn = frontal && mouth.render(level, shape);
    image.hidden = drawn;
    if (drawn) return;
    mouth.hide();
    const frame = viewing ? views[selectedView] : portraits[state] || portraits.idle;
    const source = new URL(frame + ".webp", imageFolder).href;
    if (image.src !== source) image.src = source;
  }

  mouth.canvas.classList.add("robot-mouth");
  function animateSpeech() {
    display();
    speechFrame = requestAnimationFrame(animateSpeech);
  }

  function selectView(index) {
    selectedView = index;
    slider.value = index;
    slider.setAttribute("aria-valuetext", buttons[index].textContent);
    buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
    display();
  }

  if (toggle) {
    const syncToggle = () => {
      controls.classList.toggle("hidden", !viewing);
      toggle.classList.toggle("on", viewing);
      toggle.setAttribute("aria-expanded", String(viewing));
    };
    toggle.onclick = () => {
      viewing = !viewing;
      syncToggle();
      selectView(selectedView);
    };
    syncToggle();
    window.robot = {
      get state() { return state; },
      set state(value) {
        if (state === value) return;
        state = value;
        cancelAnimationFrame(speechFrame);
        if (state === "speak") animateSpeech();
        else display();
      },
      celebrate() {
        clearTimeout(celebrationTimer);
        const face = image.hidden ? mouth.canvas : image;
        face.classList.remove("robot-celebrate");
        requestAnimationFrame(() => {
          face.classList.add("robot-celebrate");
          celebrationTimer = setTimeout(() => face.classList.remove("robot-celebrate"), 700);
        });
      }
    };
    for (const name of ["listen", "think"]) {
      const preload = new Image();
      preload.src = new URL(name + ".webp", imageFolder).href;
    }
  }

  slider.oninput = () => selectView(Number(slider.value));
  buttons.forEach((button, index) => button.onclick = () => selectView(index));
  selectView(0);
  image.addEventListener("load", display);
  mouth.ready.then(display);
})();
