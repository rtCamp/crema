<template>
  <div class="flex flex-col gap-2">
    <div class="flex flex-col gap-0.5">
      <span class="text-base font-medium text-ink-gray-8">{{
        __("Hidden fields")
      }}</span>
      <span class="text-p-sm text-ink-gray-5">{{
        __("Fields the AI never reads or writes, on the DocType given.")
      }}</span>
    </div>
    <ListViewBuilder
      class="-mx-3 sm:-mx-5"
      row-key="key"
      :columns="columns"
      :rows="
        modelValue.map((row, index) => ({
          ...row,
          key: `${row.document_type}.${row.fieldname}`,
          index,
        }))
      "
      :show-footer="false"
      :empty-state="{
        icon: 'lucide-eye-off',
        title: __('No hidden fields'),
        description: '',
      }"
    >
      <template #cell="{ column, row, item }">
        <Button
          v-if="column.key === 'remove'"
          v-show="!disabled"
          variant="ghost"
          icon="lucide-x"
          :aria-label="__('Remove')"
          @click.stop="remove(row.index)"
        />
        <span
          v-else
          class="truncate text-base text-ink-gray-7"
          :class="column.key === 'fieldname' ? 'font-mono' : ''"
        >
          {{ item }}
        </span>
      </template>
    </ListViewBuilder>
    <div v-if="!disabled" class="flex flex-col gap-2 sm:flex-row sm:items-end">
      <div class="w-full sm:w-60">
        <LinkPicker
          v-model="doctype"
          :label="__('DocType')"
          :placeholder="__('Pick a DocType')"
        />
      </div>
      <div class="w-full sm:w-60">
        <OptionPicker
          v-model="fieldname"
          :options="fieldOptions"
          :label="__('Field')"
          :placeholder="
            doctype ? __('Pick a field') : __('Pick a DocType first')
          "
        />
      </div>
      <Button
        icon-left="lucide-plus"
        :label="__('Hide field')"
        :disabled="!doctype || !fieldname"
        @click="add"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { Button } from "frappe-ui";
import { __ } from "../../boot";
import { getDoctypeFields } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import LinkPicker from "../../components/LinkPicker.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import OptionPicker from "../../components/OptionPicker.vue";

/** Crema Settings' Hidden Fields: rows of { document_type, fieldname }, the field picked from the DocType's own. */
const props = defineProps({
  modelValue: { type: Array, required: true },
  disabled: { type: Boolean, default: false },
});
const emit = defineEmits(["update:modelValue"]);

const columns = [
  { label: __("DocType"), key: "document_type", width: "16rem", mobile: true },
  { label: __("Field"), key: "fieldname", width: "16rem", mobile: true },
  { label: "", key: "remove", width: "3rem", align: "right", mobile: true },
];

const doctype = ref("");
const fieldname = ref("");
const fields = useLoader((name) => getDoctypeFields(name), {
  immediate: false,
  initial: [],
});

const LAYOUT = [
  "Section Break",
  "Column Break",
  "Tab Break",
  "HTML",
  "Button",
  "Heading",
  "Fold",
];
const fieldOptions = computed(() =>
  (fields.data.value || [])
    .filter((field) => field.fieldname && !LAYOUT.includes(field.fieldtype))
    .filter(
      (field) =>
        !props.modelValue.some(
          (row) =>
            row.document_type === doctype.value &&
            row.fieldname === field.fieldname,
        ),
    )
    .map((field) => ({
      label: field.label
        ? `${field.label} (${field.fieldname})`
        : field.fieldname,
      value: field.fieldname,
      description: field.fieldtype,
    })),
);

watch(doctype, (name) => {
  fieldname.value = "";
  fields.data.value = [];
  if (name) {
    fields.load(name);
  }
});

function add() {
  emit("update:modelValue", [
    ...props.modelValue,
    { document_type: doctype.value, fieldname: fieldname.value },
  ]);
  fieldname.value = "";
}

function remove(index) {
  emit(
    "update:modelValue",
    props.modelValue.filter((_, position) => position !== index),
  );
}
</script>
