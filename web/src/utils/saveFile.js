import { Capacitor } from '@capacitor/core';

// Saving files works differently in the Android app (a WebView): <a download>, blob links, window.open and
// window.print() do nothing there. In the app, files are written to the app's cache and handed to the share
// sheet (Save to Files / Drive / WhatsApp ...). In a browser the normal download is used.

export const isNativeApp = () => Capacitor.isNativePlatform();

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
    reader.onerror = () => reject(reader.error || new Error('Could not read the file'));
    reader.readAsDataURL(blob);
  });
}

// Save `blob` (or a `dataUrl`) as `fileName`.
export async function saveFile({ fileName, blob, dataUrl }) {
  if (isNativeApp()) {
    const [{ Filesystem, Directory }, { Share }] = await Promise.all([import('@capacitor/filesystem'), import('@capacitor/share')]);
    const data = dataUrl ? String(dataUrl).split(',')[1] : await blobToBase64(blob);
    const written = await Filesystem.writeFile({ path: fileName, data, directory: Directory.Cache, recursive: true });
    await Share.share({ title: fileName, url: written.uri, dialogTitle: 'Save or share' });
    return;
  }
  const url = dataUrl || URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  if (!dataUrl) setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// Render a printable HTML document to a multi-page A4 PDF (used in the app, where printing is unavailable).
// It is rendered in a hidden same-origin frame, so its styles never touch the app.
export async function htmlToPdfBlob(html) {
  const [{ default: html2canvas }, jspdf] = await Promise.all([import('html2canvas'), import('jspdf')]);
  const JsPDF = jspdf.jsPDF || jspdf.default;
  const frame = document.createElement('iframe');
  frame.setAttribute('aria-hidden', 'true');
  frame.style.cssText = 'position:fixed;left:-10000px;top:0;width:794px;height:1123px;border:0;visibility:hidden';
  document.body.appendChild(frame);
  try {
    const doc = frame.contentDocument;
    doc.open();
    doc.write(String(html).replace(/<script[\s\S]*?<\/script>/gi, ''));   // no auto-print in the copy
    doc.close();
    await Promise.all([...doc.images].map(img => (img.complete ? null : new Promise(r => { img.onload = r; img.onerror = r; }))));
    await new Promise(r => setTimeout(r, 100));
    const canvas = await html2canvas(doc.body, { scale: 2, backgroundColor: '#ffffff', windowWidth: 794 });
    const pdf = new JsPDF({ unit: 'pt', format: 'a4' });
    const pageW = pdf.internal.pageSize.getWidth();
    const pageH = pdf.internal.pageSize.getHeight();
    const imgH = (canvas.height * pageW) / canvas.width;
    const img = canvas.toDataURL('image/jpeg', 0.92);
    for (let y = 0; y < imgH; y += pageH) {
      if (y > 0) pdf.addPage();
      pdf.addImage(img, 'JPEG', 0, -y, pageW, imgH);
    }
    return pdf.output('blob');
  } finally {
    frame.remove();
  }
}

// One call for "print it in a browser / save a PDF in the app". In a browser `win` must be a window opened
// synchronously inside the click (popup blockers). Returns false when the browser blocked the window.
export async function printOrSavePdf({ html, fileName, win }) {
  if (isNativeApp()) {
    await saveFile({ fileName, blob: await htmlToPdfBlob(html) });
    return true;
  }
  if (!win) return false;
  win.document.open();
  win.document.write(html);
  win.document.close();
  return true;
}
