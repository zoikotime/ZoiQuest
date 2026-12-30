"use client";

import { useState } from "react";
import type { KeywordList } from "@/lib/search";
import { useProjectPath, useProjectQuery, useSearchAction } from "./hooks";
import { Choice, Field, TextInput } from "./ui";

const NEW = "new";

/**
 * Which list keywords go to: none, one of the project's lists, or a new one, named right here so that
 * nobody has to leave what they are doing to make a list first. `resolve` gives the list's id, making
 * the new list at that moment.
 */
export function useListChoice() {
  const lists = useProjectQuery<{ items: KeywordList[] }>("/lists");
  const path = useProjectPath();
  const create = useSearchAction<KeywordList>();
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const resolve = async (): Promise<string | null> => {
    if (id !== NEW) return id || null;
    const list = await create.mutateAsync({ path: path("/lists"), body: { name: name.trim() } });
    // Should the next step fail, trying again uses this list instead of making a second one.
    setId(list.id);
    setName("");
    return list.id;
  };
  return {
    id,
    setId: (next: string) => {
      create.reset();
      setId(next);
    },
    name,
    setName,
    items: lists.data?.items ?? [],
    /** False while a new list has no name yet. */
    ready: id !== NEW || name.trim() !== "",
    pending: create.isPending,
    error: create.error,
    resolve,
  };
}

export function ListChoice({ choice, label = "Also add them to a list", empty = "No list" }: { choice: ReturnType<typeof useListChoice>; label?: string; empty?: string }) {
  return (
    <div className="flex flex-wrap items-end gap-2">
      <Field label={label} className="w-52">
        <Choice value={choice.id} onChange={choice.setId} empty={empty} options={[...choice.items.map((l) => ({ value: l.id, label: l.name })), { value: NEW, label: "New list…" }]} />
      </Field>
      {choice.id === NEW && (
        <Field label="Name of the new list" className="w-52">
          <TextInput value={choice.name} onChange={choice.setName} maxLength={120} autoFocus />
        </Field>
      )}
    </div>
  );
}
