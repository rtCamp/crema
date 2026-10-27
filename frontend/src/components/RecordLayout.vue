<template>
  <!--
    A record page: tabs on the left under a 45px tab bar, each panel scrolling on its own, and the details panel on the right
    (352px, a left border): the record's ID in a 45px strip lined up with the tab bar, its summary,
    then its sections, which scroll apart from the tabs. On a phone, as MobileTicketAgent.vue does,
    the details become the first tab.
  -->
  <div class="flex min-h-0 flex-1 overflow-hidden">
    <div class="flex min-w-0 flex-1 flex-col overflow-hidden">
      <Tabs
        v-model="tabIndex"
        :tabs="allTabs"
        class="flex flex-1 flex-col overflow-hidden [&_[role='tab']]:shrink-0 [&_[role='tab']]:whitespace-nowrap [&_[role='tab']]:px-0 [&_[role='tablist']::-webkit-scrollbar]:h-0 [&_[role='tablist']]:min-h-[45px] [&_[role='tablist']]:gap-7.5 [&_[role='tablist']]:px-5 [&_[role='tabpanel']:not([hidden])]:flex [&_[role='tabpanel']:not([hidden])]:min-h-0 [&_[role='tabpanel']:not([hidden])]:grow [&_[role='tabpanel']:not([hidden])]:flex-col"
      >
        <template #tab-panel="{ tab }">
          <!-- A flex column, so a list in a tab (a plan's steps) fills it and scrolls its own rows. -->
          <div class="flex min-h-0 flex-1 flex-col overflow-y-auto">
            <div v-if="tab.value === DETAILS">
              <slot name="summary" />
              <div class="divide-y border-t">
                <slot name="side" />
              </div>
            </div>
            <slot v-else name="tab" :tab="tab.value" />
          </div>
        </template>
      </Tabs>
    </div>
    <aside
      v-if="!isMobileView"
      class="flex h-full w-[352px] shrink-0 flex-col border-s"
    >
      <button
        v-if="recordId"
        type="button"
        class="flex h-[45px] shrink-0 cursor-copy items-center gap-2 border-b px-5 text-start text-lg font-medium text-ink-gray-9"
        :title="__('Copy')"
        @click="copyId"
      >
        <span class="truncate" :class="monoId ? 'font-mono text-base' : ''">{{
          recordId
        }}</span>
      </button>
      <div class="min-h-0 flex-1 overflow-y-auto">
        <div v-if="$slots.summary" class="border-b">
          <slot name="summary" />
        </div>
        <div class="divide-y">
          <slot name="side" />
        </div>
      </div>
    </aside>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { Tabs, toast } from "frappe-ui";
import { __ } from "../boot";
import { useScreenSize } from "../composables/useScreenSize";
import { copyText } from "../utils";

/** `tabs`: [{ label, value, icon? }]; v-model is the selected tab's value. */
const props = defineProps({
  tabs: { type: Array, required: true },
  modelValue: { type: String, default: "" },
  recordId: { type: String, default: "" },
  monoId: { type: Boolean, default: false },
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

async function copyId() {
  if (await copyText(props.recordId)) {
    toast.success(__("Copied"));
  }
}
</script>
