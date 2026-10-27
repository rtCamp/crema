import { onBeforeUnmount, ref } from "vue";

/** Below Tailwind's `sm` (640px) the console uses its mobile layout, as Helpdesk's useScreenSize does. */
export function useScreenSize() {
  const media = window.matchMedia("(max-width: 639px)");
  const isMobileView = ref(media.matches);
  const update = (event) => {
    isMobileView.value = event.matches;
  };
  media.addEventListener("change", update);
  onBeforeUnmount(() => media.removeEventListener("change", update));
  return { isMobileView };
}
