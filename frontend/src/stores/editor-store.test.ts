import { beforeEach, describe, expect, it } from "vitest";
import { useEditorStore } from "./editor-store";

const store = () => useEditorStore.getState();

function connect(source: string, target: string, sourceHandle: string | null) {
  store().onConnect({ source, target, sourceHandle, targetHandle: null });
}

describe("condition branches", () => {
  beforeEach(() => store().loadFromDefinition({ nodes: [], edges: [] }));

  it("saves the branch of the handle an edge was drawn from", () => {
    connect("check", "a", "true");
    connect("check", "b", "false");
    connect("a", "c", null);
    expect(store().toDefinition().edges.map((e) => e.condition)).toEqual(["true", "false", null]);
  });

  it("restores the handle on load and survives a round trip", () => {
    connect("check", "a", "true");
    connect("check", "b", "false");
    const saved = store().toDefinition();

    store().loadFromDefinition(saved);

    expect(store().edges.map((e) => e.sourceHandle)).toEqual(["true", "false"]);
    expect(store().toDefinition()).toEqual(saved);
  });

  it("marks old condition edges with no saved branch as always followed", () => {
    store().loadFromDefinition({
      nodes: [{ id: "check", type: "condition", label: "", config: {}, position: { x: 0, y: 0 } }],
      edges: [{ id: "e1", source: "check", target: "a", condition: null }],
    });
    expect(store().edges[0].label).toBe("always");
    expect(store().toDefinition().edges[0].condition).toBeNull();
  });
});

describe("unsaved changes", () => {
  beforeEach(() =>
    store().loadFromDefinition({
      nodes: [{ id: "a", type: "code", label: "", config: {}, position: { x: 0, y: 0 } }],
      edges: [{ id: "e1", source: "a", target: "b", condition: null }],
    }),
  );

  it("ignores selecting and measuring", () => {
    store().onNodesChange([
      { id: "a", type: "select", selected: true },
      { id: "a", type: "dimensions", dimensions: { width: 200, height: 90 } },
    ]);
    store().onEdgesChange([{ id: "e1", type: "select", selected: true }]);
    expect(store().isDirty).toBe(false);
  });

  it("notices moving and deleting", () => {
    store().onNodesChange([{ id: "a", type: "position", position: { x: 5, y: 5 } }]);
    expect(store().isDirty).toBe(true);
    store().markClean();
    store().onEdgesChange([{ id: "e1", type: "remove" }]);
    expect(store().isDirty).toBe(true);
  });

  it("stays unsaved when a node is selected after an edit", () => {
    store().updateNodeLabel("a", "Renamed");
    store().onNodesChange([{ id: "a", type: "select", selected: true }]);
    expect(store().isDirty).toBe(true);
  });
});
