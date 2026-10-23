<template>
  <!--
    A record page laid out as Frappe Helpdesk's TicketAgent.vue: the main content (tabs) on the
    left, and the details panel as a fixed-width sidebar on the right with a left border
    (TicketSidebar / Resizer). On a phone, as MobileTicketAgent.vue does, the details become the
    first tab.
  -->
  <div class="flex min-h-0 flex-1 overflow-hidden">
    <div class="flex min-w-0 flex-1 flex-col overflow-hidden">
      <Tabs
        v-model="tabIndex"
        :tabs="allTabs"
        class="[&_[role=tab]]:whitespace-nowrap"
      >
        <template #tab-panel="{ tab }">
          <div v-if="tab.value === DETAILS" class="divide-y">
            <slot name="side" />
          </div>
          <slot v-else name="tab" :tab="tab.value" />
        </template>
      </Tabs>
    </div>
    <aside
      v-if="!isMobileView"
      class="flex h-full w-[352px] shrink-0 flex-col overflow-y-auto border-s"
    >
      <div class="divide-y">
        <slot name="side" />
      </div>
    </aside>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { Tabs } from "frappe-ui";
import { __ } from "../boot";
import { useScreenSize } from "../composables/useScreenSize";

/** `tabs`: [{ label, value, icon? }]; v-model is the selected tab's value. */
const props = defineProps({
  tabs: { type: Array, required: true },
  modelValue: { type: String, default: "" },
});
const emit = defineEmits(["update:modelValue"]);

const DETAILS = "__details";
const { isMobileView } = useScreenSize();
const allTabs = computed(() =>
  isMobileView.value
    ? [{ label: __("Details"), value: DETAILS }, ...props.tabs]
    : props.tabs,
);

const tabIndex = ref(0);
watch(
  [() => props.modelValue, allTabs],
  () => {
    const index = allTabs.value.findIndex(
      (tab) => tab.value === props.modelValue,
    );
    if (index >= 0) {
      tabIndex.value = index;
    } else if (tabIndex.value >= allTabs.value.length) {
      tabIndex.value = 0;
    }
  },
  { immediate: true },
);
watch(tabIndex, (index) => {
  const tab = allTabs.value[index];
  if (tab && tab.value !== DETAILS && tab.value !== props.modelValue) {
    emit("update:modelValue", tab.value);
  }
});
</script>
