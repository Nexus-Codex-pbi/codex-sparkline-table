import { formattingSettings as f, FormattingSettingsService } from "powerbi-visuals-utils-formattingmodel";
import powerbi from "powerbi-visuals-api";

// Card #1184 (G1), the grouped format layout: Appearance (Theme first), Chart settings, the visual's own cards, Licence.
//
// powerbi-visuals-utils-formattingmodel resolves EVERY slice inside a CompositeCard against the composite card's own
// name (FormattingSettingsService.populateFormattingSettingsModel calls slice.setPropertiesValues(dataViewObjects,
// card.name), and buildFormattingModel passes objectName = card.name down to getFormattingSlice and the revert
// descriptors). A Group has no object name of its own. Grouping the Title, Background, Border, Corner Accents and
// Padding cards under one composite card would therefore read and write every one of them under that card's name, and
// a report saved with 1.0.0.x (titleSettings.*, background.*, visualBorder.*, ...) would stop binding.
//
// `pinObject` keeps each slice on the capabilities object it has always lived on: the three library entry points that
// take an object name ignore the card name and use the slice's own. Power BI's formatting model allows slices from
// different objects in one card (the descriptor is per slice), so the pane groups change and the saved ids do not.
// tests/pane-layout.cjs fails if any (objectName, propertyName) pair differs from the 1.0.0.1 pane, and reads every
// saved value back through the new model.

type Slice = f.Slice;
type PinnedSlice = Slice & { pinnedObject?: string };

interface SliceMethods {
    getFormattingSlice(objectName: string, localizationManager?: powerbi.extensibility.ILocalizationManager): powerbi.visuals.FormattingSlice;
    setPropertiesValues(dataViewObjects: powerbi.DataViewObjects, objectName: string): void;
    getRevertToDefaultDescriptor(objectName: string): powerbi.visuals.FormattingDescriptor[];
}

/** Bind a slice (simple or composite) to `objectName`, whatever card or group it is shown in. Idempotent. */
export function pinObject<T extends Slice>(slice: T, objectName: string): T {
    const s = slice as unknown as PinnedSlice & SliceMethods;
    if (s.pinnedObject) return slice;
    const get = s.getFormattingSlice.bind(s), set = s.setPropertiesValues.bind(s), revert = s.getRevertToDefaultDescriptor.bind(s);
    s.getFormattingSlice = (_card, localizationManager) => get(objectName, localizationManager);
    s.setPropertiesValues = (objects, _card) => set(objects, objectName);
    s.getRevertToDefaultDescriptor = () => revert(objectName);
    s.pinnedObject = objectName;
    return slice;
}

/** The capabilities object a slice reads and writes (its pinned object). */
export const objectOf = (slice: Slice): string | undefined => (slice as PinnedSlice).pinnedObject;

export interface GroupOptions {
    /** Unique pane-only name (groups do not exist in capabilities). */
    name: string;
    /** Group heading; the card's own display name by default. */
    displayName?: string;
    /** Resource key of the group heading; the card's own key by default, so the heading reads as the card always did. */
    displayNameKey?: string;
    /** Lift this slice of the card to the group header as its on/off switch. */
    toggle?: Slice;
    collapsible?: boolean;
}

/** A simple card, shown as one collapsible group of a composite card, every slice still on the card's own object. */
export function groupFromCard(card: f.SimpleCard, options: GroupOptions): f.Group {
    const objectName = card.name;
    const lifted = options.toggle ?? card.topLevelSlice;
    const group = new f.Group({
        name: options.name,
        displayName: options.displayName ?? card.displayName,
        displayNameKey: options.displayNameKey ?? card.displayNameKey ?? objectName,
        collapsible: options.collapsible ?? true,
        topLevelSlice: lifted ? pinObject(lifted as Slice, objectName) as f.SimpleSlice<boolean> as f.ToggleSwitch : undefined,
        slices: []
    });
    // The card's slice array is read through, so a slice that a card hides (`visible = false`) or a slice the visual
    // adds stays in step with the group. The lifted toggle shows once, in the header.
    Object.defineProperty(group, "slices", {
        enumerable: true,
        get: () => card.slices.filter(sl => sl !== lifted).map(sl => pinObject(sl, objectName))
    });
    Object.defineProperty(group, "visible", { enumerable: true, get: () => card.visible !== false });
    return group;
}

/** A composite card with no object of its own: every slice in it is pinned to its own object. */
export class PaneCard extends f.CompositeCard {
    name = "";
    displayName = "";
    displayNameKey = "";
    groups: f.Group[] = [];
    constructor(name: string, displayName: string, groups: f.Group[]) {
        super();
        this.name = name; this.displayName = displayName; this.displayNameKey = name; this.groups = groups;
    }
}

/** The library's revert list for a composite card skips a slice whose NAME an earlier group already used
 *  (`getSlicesRevertToDefaultDescriptor` keys `sliceNames` by slice name across the whole card), so Background
 *  "transparency" hid Border "transparency", and Border "color" hid Corner Accents "color": "Reset to default" on
 *  Appearance would leave those two as saved. Across pinned groups the key is the (object, property) pair. */
export class PaneFormattingService extends FormattingSettingsService {
    buildFormattingModel(settings: f.Model): powerbi.visuals.FormattingModel {
        const model = super.buildFormattingModel(settings);
        for (const card of settings.cards) {
            if (!(card instanceof PaneCard)) continue;
            const built = model.cards.find(c => (c as powerbi.visuals.FormattingCard).uid === `${card.name}-card`) as powerbi.visuals.FormattingCard | undefined;
            if (built) built.revertToDefaultDescriptors = paneReverts(card);
        }
        return model;
    }
}

function paneReverts(card: PaneCard): powerbi.visuals.FormattingDescriptor[] {
    const seen = new Set<string>(), out: powerbi.visuals.FormattingDescriptor[] = [];
    for (const group of card.groups.filter(({ visible = true }) => visible)) {
        for (const slice of [group.topLevelSlice, ...(group.slices || [])]) {
            if (!slice) continue;
            for (const d of (slice as unknown as SliceMethods).getRevertToDefaultDescriptor(card.name)) {
                const key = `${d.objectName}.${d.propertyName}`;
                if (!seen.has(key)) { seen.add(key); out.push(d); }
            }
        }
    }
    return out;
}

/** Slicer Bar 1.1.1.24: one long simple card split into several groups. Every slice in the group still reads and
 *  writes `card.name` (the object it was saved under); the slice array is read through so `visible` changes made on
 *  the card's slices during update() (Number of rows) reach the pane. */
export function groupFromSlices(card: f.SimpleCard, pick: () => Slice[], options: GroupOptions): f.Group {
    const objectName = card.name;
    const group = new f.Group({
        name: options.name,
        displayName: options.displayName ?? card.displayName,
        displayNameKey: options.displayNameKey ?? options.name,
        collapsible: options.collapsible ?? true,
        slices: []
    });
    Object.defineProperty(group, "slices", { enumerable: true, get: () => pick().map(sl => pinObject(sl, objectName)) });
    Object.defineProperty(group, "visible", { enumerable: true, get: () => card.visible !== false });
    return group;
}

/** A group of an existing composite card, re-hosted in a pane card: same slices (read through, so visibility set on
 *  the original group or its slices still applies), every slice pinned to the composite card's own object. */
export function groupFromGroup(card: f.CompositeCard, source: f.Group, options: GroupOptions): f.Group {
    const objectName = card.name;
    const group = new f.Group({
        name: options.name,
        displayName: options.displayName ?? source.displayName,
        displayNameKey: options.displayNameKey ?? source.displayNameKey ?? options.name,
        collapsible: options.collapsible ?? source.collapsible ?? true,
        slices: []
    });
    Object.defineProperty(group, "slices", { enumerable: true, get: () => (source.slices || []).map(sl => pinObject(sl, objectName)) });
    Object.defineProperty(group, "visible", { enumerable: true, get: () => card.visible !== false && source.visible !== false });
    return group;
}
