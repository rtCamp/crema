<template>
  <div class="flex flex-col gap-5">
    <div class="flex flex-col gap-3 rounded-lg bg-surface-gray-1 p-4">
      <p class="text-p-sm text-ink-gray-6">
        {{
          __(
            "See whether someone can do something through the AI, and which rule decides it.",
          )
        }}
      </p>
      <div
        class="flex flex-col gap-2 text-base text-ink-gray-8 lg:flex-row lg:flex-wrap lg:items-center"
      >
        <span class="font-medium">{{ __("Can") }}</span>
        <div class="w-full lg:w-64">
          <LinkPicker
            v-model="form.user"
            doctype="User"
            title-field="full_name"
            :suggestions="userSuggestions"
            :placeholder="__('someone')"
          />
        </div>
        <span class="font-medium">{{ __("use") }}</span>
        <div class="w-full lg:w-64">
          <OptionPicker
            v-if="toolOptions.length"
            v-model="form.tool"
            :options="toolOptions"
            :placeholder="__('an action')"
          />
          <TextInput
            v-else
            v-model="form.tool"
            :debounce="400"
            :placeholder="__('tool name, e.g. get_document')"
          />
        </div>
        <span class="font-medium">{{ __("on") }}</span>
        <div class="w-full lg:w-56">
          <LinkPicker
            v-model="form.doctype"
            :placeholder="__('any DocType (optional)')"
          />
        </div>
        <span class="max-lg:hidden">?</span>
      </div>
    </div>

    <div v-if="!form.user || !form.tool" class="text-p-sm text-ink-gray-5">
      {{ __("Pick a person and an action to see the answer.") }}
    </div>
    <div
      v-else-if="result.loading.value && !result.data.value"
      class="flex items-center gap-2 text-sm text-ink-gray-5"
    >
      <LoadingIndicator class="size-4" />{{ __("Checking…") }}
    </div>
    <ErrorMessage
      v-else-if="result.error.value"
      :message="errorMessage(result.error.value)"
    />

    <template v-else-if="result.data.value">
      <div
        class="flex items-start gap-3 rounded-xl border px-4 py-3.5"
        :class="verdict.box"
        role="status"
      >
        <span
          :class="verdict.icon"
          class="mt-0.5 size-5 shrink-0"
          aria-hidden="true"
        />
        <div class="flex flex-col gap-0.5">
          <span class="text-base font-semibold">{{ verdict.title }}</span>
          <span class="text-p-sm">{{ verdict.detail }}</span>
        </div>
        <LoadingIndicator v-if="result.loading.value" class="ml-auto size-4" />
      </div>

      <ol class="flex flex-col">
        <li v-for="(gate, index) in gates" :key="gate.gate" class="flex gap-3">
          <div class="flex flex-col items-center">
            <span
              class="flex size-7 shrink-0 items-center justify-center rounded-full"
              :class="gateStyle(gate.status).dot"
            >
              <span
                :class="gateStyle(gate.status).icon"
                class="size-4"
                aria-hidden="true"
              />
            </span>
            <span
              v-if="index < gates.length - 1"
              class="w-px flex-1 bg-outline-gray-2"
              aria-hidden="true"
            />
          </div>
          <div class="flex min-w-0 flex-col gap-0.5 pb-4 pt-1">
            <span
              class="flex flex-wrap items-center gap-2 text-sm font-medium text-ink-gray-8"
            >
              {{ gate.gate }}
              <Badge
                size="sm"
                :theme="gateStyle(gate.status).theme"
                :label="gateStyle(gate.status).label"
              />
            </span>
            <span class="text-p-sm text-ink-gray-6">{{ gate.detail }}</span>
          </div>
        </li>
      </ol>
    </template>
  </div>
</template>

<script setup>
import { computed, reactive, watch } from "vue";
import { Badge, ErrorMessage, LoadingIndicator, TextInput } from "frappe-ui";
import { __, can } from "../../boot";
import { checkUserAccess } from "../../api/access";
import { errorMessage } from "../../api/client";
import { getTools } from "../../api/tools";
import { useLoader } from "../../composables/useLoader";
import LinkPicker from "../../components/LinkPicker.vue";
import OptionPicker from "../../components/OptionPicker.vue";

const props = defineProps({
  user: { type: String, default: "" },
  tool: { type: String, default: "" },
  doctype: { type: String, default: "" },
  /** Users offered before typing, e.g. those with a Crema role: [{ label, value }]. */
  userSuggestions: { type: Array, default: () => [] },
});
const emit = defineEmits(["change"]);

const form = reactive({
  user: props.user,
  tool: props.tool,
  doctype: props.doctype,
});

const tools = useLoader(() =>
  can("tools") ? getTools() : Promise.resolve(null),
);
const KIND_GROUPS = [
  { kind: "read", label: __("Read") },
  { kind: "write", label: __("Create and change") },
  { kind: "irreversible", label: __("Irreversible") },
  { kind: "destructive", label: __("Delete") },
];
const toolOptions = computed(() => {
  const list = tools.data.value?.tools || [];
  return KIND_GROUPS.map((group) => ({
    group: group.label,
    items: list
      .filter((tool) => tool.kind === group.kind)
      .map((tool) => ({
        label: tool.title || tool.name,
        value: tool.name,
        description: tool.name,
      })),
  })).filter((group) => group.items.length);
});

const result = useLoader(
  () =>
    checkUserAccess({
      user: form.user,
      tool: form.tool.trim(),
      doctype: form.doctype || undefined,
    }),
  { immediate: false },
);

let timer = null;
watch(
  () => [form.user, form.tool, form.doctype],
  () => {
    emit("change", { ...form });
    clearTimeout(timer);
    if (form.user && form.tool && form.tool.trim()) {
      timer = setTimeout(() => result.load(), 300);
    } else {
      result.data.value = null;
      result.error.value = null;
    }
  },
  { immediate: true },
);

// Keep in step when the parent prefills (e.g. from a user's page).
watch(
  () => [props.user, props.tool, props.doctype],
  ([user, tool, doctype]) => {
    form.user = user || form.user;
    form.tool = tool || form.tool;
    form.doctype = doctype || form.doctype;
  },
);

const gates = computed(() => result.data.value?.gates || []);

const STATUS = {
  pass: {
    label: __("Passes"),
    theme: "green",
    icon: "lucide-check",
    dot: "bg-surface-green-2 text-ink-green-7",
  },
  blocked: {
    label: __("Blocks"),
    theme: "red",
    icon: "lucide-x",
    dot: "bg-surface-red-2 text-ink-red-7",
  },
  confirm: {
    label: __("Asks to confirm"),
    theme: "amber",
    icon: "lucide-circle-alert",
    dot: "bg-surface-amber-2 text-ink-amber-7",
  },
  skipped: {
    label: __("Not reached"),
    theme: "gray",
    icon: "lucide-minus",
    dot: "bg-surface-gray-2 text-ink-gray-5",
  },
};

function gateStyle(status) {
  return STATUS[status] || STATUS.skipped;
}

const verdict = computed(() => {
  const value = result.data.value?.verdict;
  if (value === "allowed") {
    return {
      title: __("Allowed"),
      detail: __(
        "The call runs, and returns only what their ERP permissions let them see.",
      ),
      icon: "lucide-circle-check",
      box: "border-outline-green-3 bg-surface-green-2 text-ink-green-8",
    };
  }
  if (value === "needs_confirmation") {
    return {
      title: __("Allowed after they confirm"),
      detail: __(
        "The AI shows them a preview first, and the change runs only once they confirm it.",
      ),
      icon: "lucide-circle-alert",
      box: "border-outline-amber-3 bg-surface-amber-2 text-ink-amber-8",
    };
  }
  const blocked = gates.value.find((gate) => gate.status === "blocked");
  return {
    title: __("Not allowed"),
    detail: blocked
      ? __("Stopped at {0}: {1}", [blocked.gate, blocked.detail])
      : __("The call is refused."),
    icon: "lucide-circle-x",
    box: "border-outline-red-3 bg-surface-red-2 text-ink-red-8",
  };
});
</script>
