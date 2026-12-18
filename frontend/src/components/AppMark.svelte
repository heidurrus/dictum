<script>
  // The app icon inside the interface (side bar, onboarding): the same file as the macOS icon at small sizes,
  // docs/design/icon/dictum-mac-small.svg.
  import mark from "../assets/dictum-mark.svg";
  let { size = 20 } = $props();
</script>

<img class="app-mark" src={mark} width={size} height={size} alt="" aria-hidden="true" />

<style>
  .app-mark { display: block; flex: none; }
</style>
