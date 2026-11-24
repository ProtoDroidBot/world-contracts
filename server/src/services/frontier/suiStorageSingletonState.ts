type SingletonAvailability = (storageUnitID: number, characterID: number) => boolean;

let availability: SingletonAvailability | null = null;

/** A printed module with one physical unit and its own frozen recipe properties. */
export function isStorageModuleSingleton(item: any): boolean {
  const variant = item?.chemistryVariant;
  const properties = variant?.properties;
  return Number(item?.categoryID) === 7 && Number(item.singleton) === 1 &&
    Number(variant?.quantity) === 1 && properties !== null && typeof properties === "object" &&
    !Array.isArray(properties) && Object.entries(properties).every(([key, value]) =>
      /^[1-9]\d*$/.test(key) && Number.isSafeInteger(Number(key)) && typeof value === "number" && Number.isFinite(value));
}

export function isSuiStorageSingletonAvailable(storageUnitID: number, characterID: number): boolean {
  return availability?.(storageUnitID, characterID) === true;
}

export function registerSuiStorageSingletonAvailability(reader: SingletonAvailability): () => void {
  availability = reader;
  return () => { if (availability === reader) availability = null; };
}
