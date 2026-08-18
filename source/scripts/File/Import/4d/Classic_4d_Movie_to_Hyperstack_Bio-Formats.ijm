	//Movie to Hyperstack macro using Bio-Formats
	//August 20, 2025
	//Jeff Hardin, Univ. of Wiscomsin-Madison
	//Uses Bioformats import plugin to read a QuickTime movie file
	//and import into a  HyperStack. Allows legacy 4d footage to
	//be imported into 64-bit systems now that QuickTime for Java is deprecated.
	//A problem with virtual hyperstacks in Bioformats currently limits this plugin to memory-resident stacks only
	
	/*
	 * 
	List.setCommands;
	if (List.get("Bio-Formats Importer")!="") {
	// plugin is installed
	}
	else {
		showMessage("Plugin not found", "This script requires the Import Movie Using FFmpeg... plugin.");
		exit();
	}
	*/
	
	path = File.openDialog("Select a File");
	//print("Path:" + path);
	//open(path); // open the file
	dir = File.getParent(path);
	name = File.getName(path);
	fileSize = File.length(path)/1000000;
	formattedSize = d2s(fileSize, 2);
	showMessageWithCancel("Memory resident only","Due to a limitation in BioFormats, stacks must be loaded into RAM.\nFile size = " + formattedSize + " Mb. OK to proceed?");
	//tries to retrieve an info file. Older ones had the name ".info"; newer ones had ".txt".
	infoPath = substring(path,0,lastIndexOf(path,".")) + ".info";
	textPath = substring(path,0,lastIndexOf(path,".")) + ".txt";
	fullTextPath = path  + ".txt";
	myPath = "";
	if (File.exists(infoPath)) {myPath = infoPath;} else if (File.exists(textPath)) {myPath = textPath;} else if (File.exists(fullTextPath)) {myPath = fullTextPath;}
	//print("My path: " + myPath);
	focalPlanes = 1;
	if (myPath != "") 
	{
		//print("Found focal planes:");
		infoString = File.openAsString(myPath); // open the file
		lines=split(infoString,"\n");
		//print(lines[1]);
		movieInfo = lines[0];
		//The info files is sensitive to leading spaces in the focal plane line,
		//which I believe is due to the macro language.
		focalPlanes = parseInt(lines[1]);
		//print("Focal planes: ", focalPlanes);
	}
	else
	//if no info file with the appropriate root can be found, ask for focal planes
	{
		Dialog.create("Enter focal planes");
		Dialog.addNumber("Couldn't get focal planes. Focal planes: ", 1);
		Dialog.show();
		focalPlanes = Dialog.getNumber();;
		if (focalPlanes < 1) {focalPlanes = 1;}
		movieInfo = "";
	}
	//print("path = " + path);
	run("Bio-Formats Importer", "open=[" + path + "] color_mode=Default rois_import=[ROI manager] view=Hyperstack stack_order=XYCZT");
	//print("Got to opening movie!");
	//get total images, contained in the frames field in next line
	getDimensions(w, h, channels, slices, frames);
	//now get time points; this breaks the plugin if frames/focal planes is not an integer!
	timePoints = frames/focalPlanes;
	//print("Time points: " + timePoints);
	String.show("Movie info", "Movie info:\n"  + movieInfo + "\n" + "\n" + "Focal planes: " + focalPlanes + "\nTime points: " + timePoints);
	run("Stack to Hyperstack...", "order=xyctz channels=1 slices=" + focalPlanes + " frames=" + timePoints);