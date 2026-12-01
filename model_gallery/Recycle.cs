using System;
using System.IO;
using System.Runtime.InteropServices;

// Windows Shell interfaces, in SDK vtable order. The shell can report that a
// volume or a large item is ineligible for recycling. Veto that item up front.
[Guid("04B0F1A7-9490-44BC-96E1-4296A31252E2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComVisible(true)]
public interface IRecycleProgress {
    void StartOperations();
    void FinishOperations(int result);
    void PreRenameItem(uint flags, IntPtr item, IntPtr name);
    void PostRenameItem(uint flags, IntPtr item, IntPtr name, int result, IntPtr created);
    void PreMoveItem(uint flags, IntPtr item, IntPtr dest, IntPtr name);
    void PostMoveItem(uint flags, IntPtr item, IntPtr dest, IntPtr name, int result, IntPtr created);
    void PreCopyItem(uint flags, IntPtr item, IntPtr dest, IntPtr name);
    void PostCopyItem(uint flags, IntPtr item, IntPtr dest, IntPtr name, int result, IntPtr created);
    [PreserveSig] int PreDeleteItem(uint flags, IntPtr item);
    void PostDeleteItem(uint flags, IntPtr item, int result, IntPtr created);
    void PreNewItem(uint flags, IntPtr dest, IntPtr name);
    void PostNewItem(uint flags, IntPtr dest, IntPtr name, IntPtr template, uint attributes, int result, IntPtr created);
    void UpdateProgress(uint total, uint done);
    void ResetTimer();
    void PauseTimer();
    void ResumeTimer();
}

[ComImport, Guid("947AAB5F-0A5C-4C13-B4D6-4BF7836FC9F8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
internal interface IFileOperation {
    void Advise(IRecycleProgress sink, out uint cookie);
    void Unadvise(uint cookie);
    void SetOperationFlags(uint flags);
    void SetProgressMessage(IntPtr message);
    void SetProgressDialog(IntPtr dialog);
    void SetProperties(IntPtr properties);
    void SetOwnerWindow(IntPtr window);
    void ApplyPropertiesToItem(IntPtr item);
    void ApplyPropertiesToItems(IntPtr items);
    void RenameItem(IntPtr item, IntPtr name, IntPtr sink);
    void RenameItems(IntPtr items, IntPtr name);
    void MoveItem(IntPtr item, IntPtr dest, IntPtr name, IntPtr sink);
    void MoveItems(IntPtr items, IntPtr dest);
    void CopyItem(IntPtr item, IntPtr dest, IntPtr name, IntPtr sink);
    void CopyItems(IntPtr items, IntPtr dest);
    void DeleteItem(IntPtr item, IRecycleProgress sink);
    void DeleteItems(IntPtr items);
    void NewItem(IntPtr dest, uint attributes, IntPtr name, IntPtr template, IntPtr sink);
    void PerformOperations();
    [return: MarshalAs(UnmanagedType.Bool)] bool GetAnyOperationsAborted();
}

[ClassInterface(ClassInterfaceType.None), ComVisible(true)]
public sealed class ModelInfoRecycle : IRecycleProgress {
    private int recycled;
    public int PreDeleteItem(uint flags, IntPtr item) {
        const uint recycleIfPossible = 0x80;
        const int abort = unchecked((int)0x80004004);
        return (flags & recycleIfPossible) != 0 ? 0 : abort;
    }
    public void PostDeleteItem(uint flags, IntPtr item, int result, IntPtr created) {
        Marshal.ThrowExceptionForHR(result);
        if (created != IntPtr.Zero) recycled++;
    }
    public void StartOperations() {}
    public void FinishOperations(int result) {}
    public void PreRenameItem(uint f, IntPtr i, IntPtr n) {}
    public void PostRenameItem(uint f, IntPtr i, IntPtr n, int r, IntPtr c) {}
    public void PreMoveItem(uint f, IntPtr i, IntPtr d, IntPtr n) {}
    public void PostMoveItem(uint f, IntPtr i, IntPtr d, IntPtr n, int r, IntPtr c) {}
    public void PreCopyItem(uint f, IntPtr i, IntPtr d, IntPtr n) {}
    public void PostCopyItem(uint f, IntPtr i, IntPtr d, IntPtr n, int r, IntPtr c) {}
    public void PreNewItem(uint f, IntPtr d, IntPtr n) {}
    public void PostNewItem(uint f, IntPtr d, IntPtr n, IntPtr t, uint a, int r, IntPtr c) {}
    public void UpdateProgress(uint total, uint done) {}
    public void ResetTimer() {}
    public void PauseTimer() {}
    public void ResumeTimer() {}

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    private static extern void SHCreateItemFromParsingName(string path, IntPtr context, ref Guid iid, out IntPtr item);

    public static void Send(string[] paths) {
        Guid cls = new Guid("3AD05575-8857-4850-9277-11B85BDB8E09");
        Guid iid = new Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE");
        IFileOperation op = (IFileOperation)Activator.CreateInstance(Type.GetTypeFromCLSID(cls));
        ModelInfoRecycle sink = new ModelInfoRecycle();
        try {
            const uint recycleOnDelete = 0x80000, earlyFailure = 0x100000, addUndoRecord = 0x20000000;
            const uint silent = 4, noConfirmation = 0x10, noErrorUI = 0x400, noConnectedElements = 0x2000;
            op.SetOperationFlags(recycleOnDelete | earlyFailure | addUndoRecord | silent | noConfirmation | noErrorUI | noConnectedElements);
            foreach (string path in paths) {
                IntPtr item;
                SHCreateItemFromParsingName(path, IntPtr.Zero, ref iid, out item);
                try { op.DeleteItem(item, sink); }
                finally { Marshal.Release(item); }
            }
            op.PerformOperations();
            if (op.GetAnyOperationsAborted() || sink.recycled != paths.Length)
                throw new IOException("The shell did not recycle all selected items.");
        } finally {
            Marshal.FinalReleaseComObject(op);
        }
    }
}
